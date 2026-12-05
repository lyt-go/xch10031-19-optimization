"""通过 Vite 代理（5173）跑需求原文的完整叙事场景，只依赖标准库。"""
import json
import sys
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:5173"
failures: list[str] = []


def call(method: str, path: str, body=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode())


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + ("" if cond else f" —— {detail}"))
    if not cond:
        failures.append(name)


WHITE = "白班 08:00-16:00"

# ① 两位指挥员同时筛到北山队
screen = call("POST", "/api/scheduling/screen",
              {"forest": "北山林区", "period": WHITE, "required": 3})
avail = {t["队伍编号"]: t for t in screen["available"]}
excluded = {t["队伍编号"]: t for t in screen["excluded"]}
check("筛选返回北山队本班剩余名额", "PATR-0001" in avail and avail["PATR-0001"]["remaining_slots"] == 6)
check("已确认休整的南岭队被剔除并注明原因",
      "PATR-0004" in excluded and excluded["PATR-0004"]["reason"] == "已确认休整")

# ② 第一席（东坡）暂领北山三人，拿到经办号但无正式出发资格
r1 = call("POST", "/api/scheduling/requests", {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第一席（东坡）", "候选队伍ID": 1,
    "候选队员": ["北山-甲", "北山-乙", "北山-丙"],
    "申请内容": {"火点要求": "西坡火线，风力灭火机", "集结点": "北山营房"},
})
check("第一席暂领成功并拿到经办号", r1["ok"] and r1["entry"]["申请状态"] == "暂领", r1.get("message"))
id1 = r1["entry"]["id"]
check("暂领不能直接发令", call("POST", f"/api/scheduling/requests/{id1}/issue-order")["ok"] is False)

# ③ 第二席同选同三人：暂领被拒；改选空闲三人并先完成确认
dup = call("POST", "/api/scheduling/requests", {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第二席（西坡）", "候选队伍ID": 1,
    "候选队员": ["北山-甲", "北山-乙", "北山-丙"],
})
check("第二席重复暂领同三人被拒", dup["ok"] is False and r1["entry"]["经办号"] in dup["message"])

r2 = call("POST", "/api/scheduling/requests", {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第二席（西坡）", "候选队伍ID": 1,
    "候选队员": ["北山-丁", "北山-戊", "刘巡山"],
})
check("第二席选其他空闲队员暂领成功", r2["ok"], r2.get("message"))
id2 = r2["entry"]["id"]
c2 = call("POST", f"/api/scheduling/requests/{id2}/confirm")
check("第二席确认取得出发资格", c2["ok"] and c2["entry"]["申请状态"] == "已确认")

# 第一席（不同三人）确认成功
c1 = call("POST", f"/api/scheduling/requests/{id1}/confirm")
check("第一席不同三人确认成功", c1["ok"], c1.get("message"))

# 已确认占用下再有人同选甲乙丙，暂领仍被拒
r3 = call("POST", "/api/scheduling/requests", {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第二席（西坡）", "候选队伍ID": 1,
    "候选队员": ["北山-甲", "北山-乙", "北山-丙"],
})
check("已确认占用下重复暂领被拒", r3["ok"] is False)

# ④ 西坡从原申请重新打开：南岭队结束休整，凭原搜索条件改派（发单前）
end = call("POST", "/api/scheduling/teams/4/end-rest")
check("南岭队休整结束重新可用", end["ok"] and end["team"]["status"] == "已组建")
screen2 = call("POST", "/api/scheduling/screen",
               {"forest": "北山林区", "period": WHITE, "required": 3})
check("凭原条件重新找到刚结束休整的候补队",
      any(t["team_id"] == 4 for t in screen2["available"]))

reselect = call("POST", f"/api/scheduling/requests/{id1}/reselect", {
    "候选队伍ID": 4, "候选队员": ["南岭-甲", "南岭-乙", "南岭-丙"],
    "申请席位": "第一席（东坡）",
})
check("原申请重开改派成功", reselect["ok"], reselect.get("message"))
id4 = reselect["entry"]["id"]
check("改派保留原火点要求与原经办号关联",
      reselect["entry"]["申请内容"]["火点要求"] == "西坡火线，风力灭火机"
      and reselect["entry"]["原申请编号"] == r1["entry"]["经办号"])
check("原申请标记已改派", reselect["source_request"]["申请状态"] == "已改派")
c4 = call("POST", f"/api/scheduling/requests/{id4}/confirm")
o4 = call("POST", f"/api/scheduling/requests/{id4}/issue-order")
check("改派后确认并发单", c4["ok"] and o4["ok"] and o4["entry"]["关联指令"])

# 发单后的队伍走“返回人力占用→回到该火点继续换队”：第二席发单后退回
o2 = call("POST", f"/api/scheduling/requests/{id2}/issue-order")
check("第二席凭确认资格发单", o2["ok"] and o2["entry"]["关联指令"])
back = call("POST", f"/api/scheduling/requests/{id2}/return", {"remark": "队伍返航"})
check("队伍返回释放占用并联动撤回指令",
      back["ok"] and back["entry"]["申请状态"] == "已退回" and back["order"]["status"] == "已撤回")
# 已退回申请不能再改派，只能为该火点新办申请接续
reject_reselect = call("POST", f"/api/scheduling/requests/{id2}/reselect", {
    "候选队伍ID": 5, "候选队员": ["北备-甲", "北备-乙", "北备-丙"],
})
check("已退回申请不能再改派", reject_reselect["ok"] is False)
renew = call("POST", "/api/scheduling/requests", {
    "关联火情": "FR-004（北山西坡火情）", "所属林区": "北山林区", "可出勤时段": WHITE,
    "需求人数": 3, "申请席位": "第二席（西坡）", "候选队伍ID": 5,
    "候选队员": ["北备-甲", "北备-乙", "北备-丙"],
})
check("火点可新办申请继续换队", renew["ok"])

# ⑤ 占用台账：核对两次申请的实际占用归属，同一人不会被两张指令批准
ledger = call("GET", f"/api/scheduling/occupancy?period={urllib.parse.quote(WHITE)}")
members = [e["member"] for e in ledger["entries"]]
check("台账无同一人员重复占用", len(members) == len(set(members)))
seat1 = {e["member"] for e in ledger["entries"] if e["申请席位"] == "第一席（东坡）"}
seat2 = {e["member"] for e in ledger["entries"] if e["申请席位"] == "第二席（西坡）"}
check("占用归属清晰：第一席南岭三人、第二席北山后备三人",
      seat1 == {"南岭-甲", "南岭-乙", "南岭-丙"}
      and seat2 == {"北备-甲", "北备-乙", "北备-丙"})

# ⑥ 第二席新办申请确认后再退回，火点名额恢复
id5 = renew["entry"]["id"]
check("新办申请先确认取得资格", call("POST", f"/api/scheduling/requests/{id5}/confirm")["ok"])
back2 = call("POST", f"/api/scheduling/requests/{id5}/return", {"remark": "返航"})
check("第二席新申请退回成功", back2["ok"] and back2["entry"]["申请状态"] == "已退回")
screen3 = call("POST", "/api/scheduling/screen",
               {"forest": "北山林区", "period": WHITE, "required": 3})
bs = next(t for t in screen3["available"] if t["team_id"] == 1)
check("退回后北山队名额恢复为6", bs["remaining_slots"] == 6)

print("\n" + ("全部通过" if not failures else f"失败 {len(failures)}：{failures}"))
sys.exit(1 if failures else 0)
