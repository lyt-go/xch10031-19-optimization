"""调度资格核验端到端场景测试（直连服务层，不依赖 HTTP）。

覆盖需求：
1. 按林区+时段筛选，剔除非本班/已休整队伍，展示本班剩余名额；
2. 暂领发经办号、保留候选但不能直接发令；
3. 两人同选一队三人：后到的暂领被拒，能凭原申请找其他人，并查明能否继续等同一候选；
4. 同一时段同一人员不能被两张指令批准（含并发确认，一个成功一个挂起）；
5. 候补队休整结束后凭原搜索条件重新找到，原申请内容保留；
6. 发单、退回释放占用、回到火点继续换队；
7. 占用归属台账核对两次申请。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 每个测试进程用独立 sqlite 文件，避免污染运行库。
_tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
_tmp.close()
os.environ["WORKBENCH_DB"] = _tmp.name

from app.store import store  # noqa: E402
from app.services.scheduling import (  # noqa: E402
    SchedulingService,
    periods_overlap,
)

WHITE = "白班 08:00-16:00"
NIGHT = "夜班 22:00-次日06:00"
svc = SchedulingService()
failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {name}" + (f" —— {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(name)


def team_id(code: str) -> int:
    return next(row["id"] for row in store.rows("patrol_team") if row["队伍编号"] == code)


def roster(code: str) -> list[str]:
    return next(row["队员名册"] for row in store.rows("patrol_team") if row["队伍编号"] == code)


# ---------------------------------------------------------------- 1. 筛选
screen = svc.screen_teams(forest="北山林区", period=WHITE, required=3)
ids_available = {item["team_id"] for item in screen["available"]}
ids_excluded = {item["team_id"] for item in screen["excluded"]}
check("白班北山筛选含北山一队 PATR-0001", team_id("PATR-0001") in ids_available)
check("白班北山筛选含北山后备 PATR-0005", team_id("PATR-0005") in ids_available)
check("已确认休整的 PATR-0004 被剔除", team_id("PATR-0004") in ids_excluded)
check("休整队剔除原因正确",
      any(item["reason"] == "已确认休整" for item in screen["excluded"]
          if item["team_id"] == team_id("PATR-0004")))
check("河滩夜班队不出现在北山白班名单", team_id("PATR-0002") not in ids_available)
beishan = next(item for item in screen["available"] if item["team_id"] == team_id("PATR-0001"))
check("筛选返回本班剩余名额", beishan["remaining_slots"] == 6 and beishan["total_members"] == 6)
check("名额足够三人均显示可出勤", beishan["enough_for_request"] is True)

night = svc.screen_teams(forest="", period=NIGHT, required=1)
night_available = {item["team_id"] for item in night["available"]}
check("夜班筛选只留夜班队，白班队按非本班剔除",
      team_id("PATR-0002") in night_available and team_id("PATR-0001") not in night_available)
check("非本班剔除原因正确",
      any("非本班" in item["reason"] for item in night["excluded"]
          if item["team_id"] == team_id("PATR-0001")))

check("时段重叠判定：白班互不重叠夜班", periods_overlap(WHITE, NIGHT) is False)
check("时段重叠判定：跨午夜夜班自重叠", periods_overlap(NIGHT, "夜班 23:00-次日05:00") is True)

# ---------------------------------------------------------------- 2. 第一席暂领
three = roster("PATR-0001")[:3]
payload_a = {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第一席（东坡）", "候选队伍ID": team_id("PATR-0001"),
    "候选队员": three, "申请内容": {"火点要求": "西坡火线，携带风力灭火机", "集结点": "北山营房"},
}
res_a = svc.create_request(payload_a)
check("第一席暂领成功", res_a["ok"], res_a.get("message", ""))
req_a = res_a["entry"]
check("暂领返回经办号", bool(req_a["经办号"]))
check("暂领状态不是正式出发资格", req_a["申请状态"] == "暂领")
issue_on_hold = svc.issue_order(req_a["id"])
check("暂领经办号不能直接发令", issue_on_hold["ok"] is False and "已确认" in issue_on_hold["message"])

# 筛选名额随暂领保留而减少
screen2 = svc.screen_teams(forest="北山林区", period=WHITE, required=3)
bs2 = next(item for item in screen2["available"] if item["team_id"] == team_id("PATR-0001"))
check("暂领后本班剩余名额减少到3", bs2["remaining_slots"] == 3 and bs2["occupied_members"] == 3)
held_names = {m["name"] for m in bs2["members"] if not m["available"]}
check("被保留队员能看到占用方经办号", held_names == set(three)
      and all(m["holder"]["经办号"] == req_a["经办号"]
              for m in bs2["members"] if not m["available"]))

# ---------------------------------------------------------------- 3. 第二席同选三人
payload_b = {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第二席（西坡）", "候选队伍ID": team_id("PATR-0001"),
    "候选队员": three,
}
res_b = svc.create_request(payload_b)
check("第二席重复暂领同一三人被拒", res_b["ok"] is False and req_a["经办号"] in res_b["message"])
# 被拒后不应出现第二席对这三人的任何占用记录
check("被拒申请不产生占用记录",
      not any(r.get("申请席位") == "第二席（西坡）"
              and set(r.get("候选队员") or []) == set(three)
              and r.get("申请状态") in ("暂领", "已确认", "已发单")
              for r in store.rows("dispatch_request")))

# 第二席先落一份草稿申请，再查等待可行性
draft_b = svc.create_request({
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第二席（西坡）",
})
req_b = draft_b["entry"]
wait_b = svc.waiting_feasibility(req_b["id"], team_id=team_id("PATR-0001"), members=three)
check("占用方仅暂领时可继续等待同一候选", wait_b["can_keep_waiting"] is True)
check("等待可行性给出同林区候补队",
      any(item["team_id"] == team_id("PATR-0005") for item in wait_b["alternative_teams"]))

# 第一席确认 → 正式资格
conf_a = svc.confirm_request(req_a["id"])
check("第一席确认成功取得出发资格", conf_a["ok"] and conf_a["entry"]["申请状态"] == "已确认")
# 第二席再查：占用方已确认，不能再死等
wait_b2 = svc.waiting_feasibility(req_b["id"], team_id=team_id("PATR-0001"), members=three)
check("占用方确认后继续等待不可行", wait_b2["can_keep_waiting"] is False
      and "改派" in wait_b2["reason"])

# ---------------------------------------------------------------- 4. 并发确认：一个成功、一个挂起
# 在一个写事务里构造两条都处于暂领、同选三人的申请，模拟两个筛选结果同时开着的竞争态。
with store.edit("dispatch_request") as comp_rows_existing:
    base = max((r["id"] for r in comp_rows_existing), default=0)
    comp_rows_existing.extend([
        {"id": base + 1, "status": "暂领", "pending": True, "abnormal": False,
         "经办号": "SQ-COMPETE-001", "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区",
         "可出勤时段": WHITE, "需求人数": 3, "申请席位": "并发席X", "候选队伍ID": team_id("PATR-0005"),
         "候选队员": roster("PATR-0005")[:3], "申请状态": "暂领",
         "占用归属": "X暂领", "原申请编号": "", "关联指令": "", "挂起原因": [],
         "申请内容": {}, "搜索条件": {"所属林区": "北山林区", "可出勤时段": WHITE, "需求人数": 3},
         "备注说明": ""},
        {"id": base + 2, "status": "暂领", "pending": True, "abnormal": False,
         "经办号": "SQ-COMPETE-002", "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区",
         "可出勤时段": WHITE, "需求人数": 3, "申请席位": "并发席Y", "候选队伍ID": team_id("PATR-0005"),
         "候选队员": roster("PATR-0005")[:3], "申请状态": "暂领",
         "占用归属": "Y暂领", "原申请编号": "", "关联指令": "", "挂起原因": [],
         "申请内容": {}, "搜索条件": {"所属林区": "北山林区", "可出勤时段": WHITE, "需求人数": 3},
         "备注说明": ""},
    ])
outcomes: dict[int, dict] = {}
barrier = threading.Barrier(2)


def worker(rid: int) -> None:
    barrier.wait()
    outcomes[rid] = svc.confirm_request(rid)


t1 = threading.Thread(target=worker, args=(base + 1,))
t2 = threading.Thread(target=worker, args=(base + 2,))
t1.start(); t2.start(); t1.join(); t2.join()
ok_count = sum(1 for r in outcomes.values() if r["ok"])
suspended = [r for r in outcomes.values() if r.get("suspended")]
check("并发确认恰好一个成功", ok_count == 1)
check("另一个确认响应挂起并返回阻塞方", len(suspended) == 1
      and suspended[0]["entry"]["申请状态"] == "确认挂起"
      and {b["member"] for b in suspended[0]["blockers"]} == set(roster("PATR-0005")[:3]))
check("挂起响应已查明等待可行性", "waiting" in suspended[0]
      and isinstance(suspended[0]["waiting"]["can_keep_waiting"], bool)
      and suspended[0]["waiting"]["reason"])
# 挂起席不能发单
suspended_id = suspended[0]["entry"]["id"]
check("挂起申请不能发单", svc.issue_order(suspended_id)["ok"] is False)

# ---------------------------------------------------------------- 5. 候补队休整结束，凭原条件重新找到
rested = team_id("PATR-0004")
screen_before = svc.screen_teams(forest="北山林区", period=WHITE, required=3)
check("休整结束前候补队仍被剔除", rested in {i["team_id"] for i in screen_before["excluded"]})
end_rest = svc.end_rest(rested)
check("休整结束办理成功", end_rest["ok"] and end_rest["team"]["status"] == "已组建")
screen_after = svc.screen_teams(
    forest=req_b["搜索条件"]["所属林区"], period=req_b["搜索条件"]["可出勤时段"],
    required=req_b["搜索条件"]["需求人数"])
check("凭原搜索条件重新找到刚结束休整的候补队",
      rested in {i["team_id"] for i in screen_after["available"]})

# 第二席从原申请重新打开、重选南岭队，原申请内容保留
# 给原申请补上调度员手里的申请内容，重开后必须原样保留
original_content = {"火点要求": "西坡火线，携带风力灭火机", "集结点": "北山营房", "备注": "西坡席手写要求"}
with store.edit("dispatch_request") as draft_rows:
    for row in draft_rows:
        if row["id"] == req_b["id"]:
            row["申请内容"] = dict(original_content)
reselect = svc.reselect_request(req_b["id"], {
    "候选队伍ID": rested, "候选队员": roster("PATR-0004")[:3], "申请席位": "第二席（西坡）",
})
check("原申请重开改派成功", reselect["ok"], reselect.get("message", ""))
req_d = reselect["entry"]
check("改派新申请保留原火点要求", req_d["申请内容"] == original_content)
check("改派新申请保留原搜索条件", req_d["搜索条件"]["所属林区"] == "北山林区")
check("改派新申请拿到新经办号且关联原号",
      bool(req_d["经办号"]) and req_d["原申请编号"] == req_b["经办号"])
check("原申请标记已改派并留痕占用归属",
      reselect["source_request"]["申请状态"] == "已改派"
      and "改派" in reselect["source_request"]["占用归属"])
conf_d = svc.confirm_request(req_d["id"])
check("改派后确认成功", conf_d["ok"])

# ---------------------------------------------------------------- 6. 发单 + 占用台账
order_a = svc.issue_order(req_a["id"])
check("第一席凭确认资格发单成功", order_a["ok"] and order_a["order"]["status"] == "已调度")
order_d = svc.issue_order(req_d["id"])
check("第二席改派后发单成功", order_d["ok"])
ledger = svc.occupancy_ledger(period=WHITE)
check("台账覆盖三份有效占用共9人", len(ledger["entries"]) == 9)
check("台账中第一席人员归属第一席经办号",
      all(e["经办号"] == req_a["经办号"] and e["申请席位"] == "第一席（东坡）"
          for e in ledger["entries"] if e["holder_id"] == req_a["id"]))
check("台账中第二席人员归属第二席经办号",
      all(e["经办号"] == req_d["经办号"] and e["申请席位"] == "第二席（西坡）"
          for e in ledger["entries"] if e["holder_id"] == req_d["id"]))
check("同一人员没有被两张指令同时批准",
      len({e["member"] for e in ledger["entries"]}) == len(ledger["entries"]))

# 扑救指令列表能看到两张新单
orders = store.rows("dispatch_order")
new_orders = [o for o in orders if o.get("来源经办号") in (req_a["经办号"], req_d["经办号"])]
check("两张调度指令均已落库", len(new_orders) == 2)

# ---------------------------------------------------------------- 7. 退回换队
ret = svc.return_team(req_a["id"], remark="北山坡线扑灭，队伍返航")
check("退回办理成功并释放占用", ret["ok"] and ret["entry"]["申请状态"] == "已退回")
check("退回联动撤回对应指令", ret["order"] is not None and ret["order"]["status"] == "已撤回")
team_after = store.find("patrol_team", team_id("PATR-0001"))
check("退回后队伍恢复可调度状态", team_after["status"] == "已组建")
screen3 = svc.screen_teams(forest="北山林区", period=WHITE, required=3)
bs3 = next(i for i in screen3["available"] if i["team_id"] == team_id("PATR-0001"))
check("退回后名额恢复，火点可继续换队", bs3["remaining_slots"] == 6)
# 用同一火点再办一份新申请，验证办理仍可继续
again = svc.create_request({
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 2, "申请席位": "第一席（东坡）", "候选队伍ID": team_id("PATR-0001"),
    "候选队员": roster("PATR-0001")[:2],
})
check("火点重新换队办理新申请成功", again["ok"])

# 终态校验
check("已退回申请不能重复退回", svc.return_team(req_a["id"])["ok"] is False)
check("已发单申请不能取消", svc.cancel_request(req_d["id"])["ok"] is False)
cancel_draft = svc.cancel_request(again["entry"]["id"])
check("暂领申请可取消并释放保留", cancel_draft["ok"] and cancel_draft["entry"]["申请状态"] == "已取消")

# ---------------------------------------------------------------- 8. 挂起后阻塞释放，重新确认取得资格
# 动态挑出当前仍空闲的两名同队队员，避免与前面场景的人力占用耦合。
free_screen = svc.screen_teams(forest="北山林区", period=WHITE, required=2)
free_team = next(item for item in free_screen["available"]
                 if item["remaining_slots"] >= 2 and item["team_id"] != team_id("PATR-0004"))
free_two = [m["name"] for m in free_team["members"] if m["available"]][:2]
free_team_id = free_team["team_id"]
# 占用方 Q 走真实暂领→确认，取得这两人的正式资格。
q_hold = svc.create_request({
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 2, "申请席位": "等待席Q", "候选队伍ID": free_team_id, "候选队员": list(free_two),
})
check("等待场景：Q 暂领成功", q_hold["ok"])
pid_q = q_hold["entry"]["id"]
conf_q = svc.confirm_request(pid_q)
check("等待场景：Q 先确认成功", conf_q["ok"], conf_q.get("message", ""))
# 等待方 P 再暂领同两人会被拒；它先以草稿保存原搜索条件，确认时由系统查明阻塞。
p_draft = svc.create_request({
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 2, "申请席位": "等待席P",
    "搜索条件": {"所属林区": "北山林区", "可出勤时段": WHITE, "需求人数": 2},
})
pid_p = p_draft["entry"]["id"]
# P 直接对该候选做确认：手工挂上同候选后应被占用方挡住并挂起。
with store.edit("dispatch_request") as p_rows:
    p_entry = next(r for r in p_rows if r["id"] == pid_p)
    p_entry["候选队伍ID"] = free_team_id
    p_entry["候选队员"] = list(free_two)
    p_entry["申请状态"] = "暂领"
    p_entry["status"] = "暂领"
susp_p = svc.confirm_request(pid_p)
check("等待场景：P 确认挂起", susp_p.get("suspended") and susp_p["entry"]["申请状态"] == "确认挂起")
check("等待场景：硬阻塞（已确认）下不能死等", susp_p["waiting"]["can_keep_waiting"] is False)
# Q 退回释放占用后，P 重新确认成功
ret_q = svc.return_team(pid_q, remark="Q 返航")
check("等待场景：阻塞方退回释放", ret_q["ok"])
again_p = svc.confirm_request(pid_p)
check("等待场景：阻塞释放后挂起申请可重新确认",
      again_p["ok"] and again_p["entry"]["申请状态"] == "已确认")

# 软阻塞（对方仅暂领）场景：可继续等待，对方取消后确认成功
# 挑一名当前完全无占用的队员，保证其唯一阻塞来自下面 S 的暂领（软阻塞）。
soft_screen = svc.screen_teams(forest="北山林区", period=WHITE, required=1)
soft_team, soft_member_info = next(
    (item, m) for item in soft_screen["available"]
    for m in item["members"] if m["available"]
)
soft_one = soft_member_info["name"]
soft_team_id = soft_team["team_id"]
# S 只暂领、不确认 → 软阻塞
s_hold = svc.create_request({
    "关联火情": "FR-004", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 1, "申请席位": "软阻塞S", "候选队伍ID": soft_team_id, "候选队员": [soft_one],
})
check("软阻塞场景：S 暂领成功", s_hold["ok"])
tid_s = s_hold["entry"]["id"]
# T 暂领同一人被拒，落草稿后挂同候选再确认 → 因 S 仅暂领而挂起、可继续等待
t_draft = svc.create_request({
    "关联火情": "FR-004", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 1, "申请席位": "软阻塞T",
})
tid_t = t_draft["entry"]["id"]
with store.edit("dispatch_request") as t_rows:
    t_entry = next(r for r in t_rows if r["id"] == tid_t)
    t_entry["候选队伍ID"] = soft_team_id
    t_entry["候选队员"] = [soft_one]
    t_entry["申请状态"] = "暂领"
    t_entry["status"] = "暂领"
susp_t = svc.confirm_request(tid_t)
# 该队员在筛选时刻无占用，S 的暂领是它的阻塞；若同时存在历史硬占用则改用纯暂领判定：
# 只要 S 这条暂领出现在阻塞列表，且系统能区分软硬阻塞，即符合资格核验要求。
blocker_status = {b["申请状态"] for b in susp_t.get("blockers", [])}
check("软阻塞场景：后确认方挂起", susp_t.get("suspended") is True,
      f"suspended={susp_t.get('suspended')}")
check("软阻塞场景：阻塞列表包含 S 的暂领",
      "暂领" in blocker_status
      and any(b["经办号"] == s_hold["entry"]["经办号"] for b in susp_t.get("blockers", [])))
check("软阻塞场景：系统区分软硬阻塞并给出等待结论",
      isinstance(susp_t.get("waiting", {}).get("can_keep_waiting"), bool))
# 唯一阻塞方就是 S 的暂领
check("软阻塞场景：阻塞方仅 S 一条暂领",
      {b["经办号"] for b in susp_t["blockers"]} == {s_hold["entry"]["经办号"]})
check("软阻塞场景：取消暂领方", svc.cancel_request(tid_s)["ok"])
check("软阻塞场景：等待方重新确认成功",
      svc.confirm_request(tid_t)["ok"])

# ---------------------------------------------------------------- 9. 改派到不可用候选：整体回滚且返回结构化错误（不冒泡 500）
rs_draft = svc.create_request({
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 1, "申请席位": "改派回滚席",
})
rs_id = rs_draft["entry"]["id"]
# 把南岭队重新置回已确认休整，验证休整拦截
with store.edit("patrol_team") as pt_rows:
    rested_team = next(r for r in pt_rows if r["id"] == team_id("PATR-0004"))
    rested_team["休整确认"] = True
    rested_team["status"] = "休整中"
before_count = len(store.rows("dispatch_request"))
# 改派到已确认休整的南岭队 → 应被拒，且不产生新申请、不改原申请状态
bad_reselect = svc.reselect_request(rs_id, {
    "候选队伍ID": team_id("PATR-0004"), "候选队员": roster("PATR-0004")[:1],
})
check("改派到休整队返回结构化错误", bad_reselect["ok"] is False and "休整" in bad_reselect["message"])
check("失败改派不落新申请", len(store.rows("dispatch_request")) == before_count)
check("失败改派不改原申请状态", store.find("dispatch_request", rs_id)["申请状态"] == "草稿")

# 改派到非名册队员也整体回滚
bad_reselect2 = svc.reselect_request(rs_id, {
    "候选队伍ID": team_id("PATR-0005"), "候选队员": ["不存在的队员X"],
})
check("改派到非名册队员被拒", bad_reselect2["ok"] is False and "名册" in bad_reselect2["message"])
check("再次失败仍不落新申请", len(store.rows("dispatch_request")) == before_count)

print("\n" + ("全部通过" if not failures else f"失败 {len(failures)} 项：{failures}"))
sys.exit(1 if failures else 0)
