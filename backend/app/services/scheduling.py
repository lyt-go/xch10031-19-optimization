"""调度资格核验门面：把队伍筛选、暂领/确认、发单和退回串成一条资格链。

设计要点：
- 所有写操作都在 store.edit_modules 跨模块事务里完成，申请、队伍、指令同进同退；
- BEGIN IMMEDIATE 让写事务串行执行，两个指挥席同时确认同一队时只有一个能成功；
- 人员×时段占用统一由 occupying_requests() 实时计算，暂领即保留候选、确认才算正式资格，
  同一名队员在同一时段不可能同时出现在两张有效指令里；
- 筛选条件与申请内容快照存在申请记录上，候补队休整结束后可凭原条件重新搜索、原样重开。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.store import store
from app.services.dispatch_request import OCCUPYING_STATUSES, RELEASED_STATUSES

PATROL = "patrol_team"
REQUEST = "dispatch_request"
ORDER = "dispatch_order"
FIRE = "fire_report"

SHIFT_PATTERN = re.compile(r"(\d{1,2}):(\d{2})\s*[-–~至]\s*次日?\s*(\d{1,2}):(\d{2})")
HEADCOUNT_PATTERN = re.compile(r"(\d+)")


# --------------------------------------------------------------------------
# 纯函数辅助：时段、人数、占用口径
# --------------------------------------------------------------------------

def shift_label(period: str) -> str:
    """从“白班 08:00-16:00”里取班次名，取不到就退化为整串，用于同班次粗匹配。"""
    head = str(period or "").strip().split()
    return head[0] if head else str(period or "").strip()


def shift_minutes(period: str) -> list[tuple[int, int]] | None:
    """把“08:00-16:00 / 22:00-次日06:00”解析成分钟区间（支持跨午夜）。"""
    text = str(period or "")
    match = SHIFT_PATTERN.search(text)
    if not match:
        return None
    sh, sm, eh, em = (int(part) for part in match.groups())
    start = sh * 60 + sm
    end = eh * 60 + em
    if end <= start:  # 跨午夜
        return [(start, 24 * 60), (0, end)]
    return [(start, end)]


def periods_overlap(left: str, right: str) -> bool:
    """判断两个可出勤时段是否重叠；解析不出精确区间时按班次名一致判定。"""
    ranges_a = shift_minutes(left)
    ranges_b = shift_minutes(right)
    if ranges_a and ranges_b:
        return any(a0 < b1 and b0 < a1 for a0, a1 in ranges_a for b0, b1 in ranges_b)
    return shift_label(left) == shift_label(right) and bool(shift_label(left))


def parse_headcount(value: Any) -> int:
    match = HEADCOUNT_PATTERN.search(str(value or ""))
    return int(match.group(1)) if match else 0


def next_handling_number(rows: list[dict[str, Any]]) -> str:
    stamp = datetime.now().strftime("%Y%m%d")
    prefix = f"SQ-{stamp}-"
    serial = 1
    for row in rows:
        number = str(row.get("经办号") or "")
        if number.startswith(prefix):
            try:
                serial = max(serial, int(number.rsplit("-", 1)[1]) + 1)
            except ValueError:
                continue
    return f"{prefix}{serial:03d}"


def occupying_requests(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """仍在占用人力的申请：暂领（候选保留）、已确认、已发单。"""
    return [row for row in rows if row.get("申请状态") in OCCUPYING_STATUSES]


def member_holders(rows: list[dict[str, Any]], team_id: int, member: str,
                   period: str, *, exclude_id: int | None = None) -> list[dict[str, Any]]:
    """查某名队员在某时段的占用方，可排除当前申请自身。"""
    holders = []
    for row in occupying_requests(rows):
        if exclude_id is not None and row.get("id") == exclude_id:
            continue
        if row.get("候选队伍ID") != team_id:
            continue
        if member not in (row.get("候选队员") or []):
            continue
        if not periods_overlap(period, str(row.get("可出勤时段") or "")):
            continue
        holders.append(row)
    return holders


def team_roster(team: dict[str, Any]) -> list[str]:
    roster = team.get("队员名册") or []
    return [str(name) for name in roster]


# --------------------------------------------------------------------------
# 门面服务
# --------------------------------------------------------------------------

class SchedulingService:
    # -------------------------------------------------- 查询：队伍筛选 ----
    def screen_teams(self, *, forest: str, period: str, required: int = 0,
                     team_id: int | None = None) -> dict[str, Any]:
        """按所属林区 + 可出勤时段筛选本班可用队伍，并给出本班剩余名额。

        非本班（时段不重叠）和已确认休整的队伍进入 excluded，不进入可选项。
        """
        teams = store.rows(PATROL)
        requests = store.rows(REQUEST)
        available: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        for team in teams:
            if team_id is not None and team.get("id") != team_id:
                continue
            reason = None
            if forest and forest not in str(team.get("所属林区") or ""):
                reason = "所属林区不匹配"
            elif not periods_overlap(period, str(team.get("可出勤时段") or "")):
                reason = f"非本班（队伍时段：{team.get('可出勤时段') or '未登记'}）"
            elif team.get("休整确认") or team.get("status") == "休整中":
                reason = "已确认休整"
            if reason:
                excluded.append({
                    "team_id": team.get("id"),
                    "队伍编号": team.get("队伍编号"),
                    "所属林区": team.get("所属林区"),
                    "可出勤时段": team.get("可出勤时段"),
                    "status": team.get("status"),
                    "reason": reason,
                })
                continue
            available.append(self._team_availability(team, requests, period, required))
        available.sort(key=lambda item: item["remaining_slots"], reverse=True)
        return {
            "criteria": {"所属林区": forest, "可出勤时段": period, "需求人数": required},
            "available": available,
            "excluded": excluded,
        }

    def _team_availability(self, team: dict[str, Any], requests: list[dict[str, Any]],
                           period: str, required: int) -> dict[str, Any]:
        roster = team_roster(team)
        members = []
        occupied = 0
        for name in roster:
            holders = member_holders(requests, team["id"], name, period)
            holder = holders[0] if holders else None
            if holder:
                occupied += 1
            members.append({
                "name": name,
                "available": holder is None,
                "holder": None if holder is None else {
                    "经办号": holder.get("经办号"),
                    "申请席位": holder.get("申请席位"),
                    "申请状态": holder.get("申请状态"),
                    "关联火情": holder.get("关联火情"),
                },
            })
        total = len(roster) or parse_headcount(team.get("队伍人数"))
        remaining = total - occupied
        return {
            "team_id": team["id"],
            "队伍编号": team.get("队伍编号"),
            "所属林区": team.get("所属林区"),
            "可出勤时段": team.get("可出勤时段"),
            "status": team.get("status"),
            "total_members": total,
            "occupied_members": occupied,
            "remaining_slots": remaining,
            "enough_for_request": remaining >= required,
            "members": members,
        }

    def team_members(self, team_id: int, period: str) -> dict[str, Any]:
        """候选页打开单队：逐人返回本班是否可领、被谁占用。"""
        team = store.find(PATROL, team_id)
        if team is None:
            return {"ok": False, "message": f"队伍 {team_id} 不存在或已归档"}
        availability = self._team_availability(team, store.rows(REQUEST), period, 0)
        return {"ok": True, "team": availability}

    def occupancy_ledger(self, *, team_id: int | None = None,
                         period: str | None = None) -> dict[str, Any]:
        """人员×时段占用台账，用于核对两次申请的实际占用归属。"""
        requests = occupying_requests(store.rows(REQUEST))
        entries = []
        for row in requests:
            if team_id is not None and row.get("候选队伍ID") != team_id:
                continue
            if period and not periods_overlap(period, str(row.get("可出勤时段") or "")):
                continue
            for name in row.get("候选队员") or []:
                entries.append({
                    "member": name,
                    "team_id": row.get("候选队伍ID"),
                    "队伍编号": row.get("候选队伍"),
                    "period": row.get("可出勤时段"),
                    "holder_id": row.get("id"),
                    "经办号": row.get("经办号"),
                    "申请席位": row.get("申请席位"),
                    "关联火情": row.get("关联火情"),
                    "申请状态": row.get("申请状态"),
                    "占用归属": row.get("占用归属"),
                })
        entries.sort(key=lambda item: (str(item["队伍编号"]), str(item["member"])))
        return {"total": len(entries), "entries": entries}

    # -------------------------------------------------- 写：申请暂领 ----
    def create_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        """登记调度申请（草稿），保存搜索条件与申请内容；可带候选直接暂领。"""
        with store.edit_modules((REQUEST, PATROL)) as snapshots:
            rows = snapshots[REQUEST]
            entry = self._new_draft(rows, payload)
            if payload.get("候选队伍ID") is not None:
                try:
                    self._validate_hold(
                        payload.get("候选队伍ID"),
                        list(payload.get("候选队员") or []),
                        str(payload.get("可出勤时段") or ""),
                        str(payload.get("所属林区") or ""),
                        int(payload.get("需求人数") or 0),
                        snapshots,
                        exclude_id=entry["id"],
                    )
                except _Rollback as exc:
                    return {"ok": False, "message": str(exc)}
                rows.append(entry)
                result = self._hold(entry, payload, snapshots)
                return {"ok": True, "message": result["message"], "entry": result["entry"]}
            rows.append(entry)
            return {"ok": True, "message": "调度申请已保存为草稿，候选与申请内容已保留", "entry": entry}

    def _new_draft(self, rows: list[dict[str, Any]], payload: dict[str, Any]) -> dict[str, Any]:
        required = int(payload.get("需求人数") or 0)
        team_id = payload.get("候选队伍ID")
        team = store.find(PATROL, team_id) if team_id is not None else None
        entry = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "草稿",
            "pending": True,
            "abnormal": False,
            "经办号": next_handling_number(rows),
            "关联火情": payload.get("关联火情", ""),
            "所属林区": payload.get("所属林区", ""),
            "可出勤时段": payload.get("可出勤时段", ""),
            "需求人数": required,
            "申请席位": payload.get("申请席位", ""),
            "候选队伍ID": team_id,
            "候选队伍": team.get("队伍编号") if team else payload.get("候选队伍", ""),
            "候选队员": list(payload.get("候选队员") or []),
            "申请状态": "草稿",
            "占用归属": "",
            "原申请编号": payload.get("原申请编号", ""),
            "关联指令": "",
            "挂起原因": [],
            "申请内容": dict(payload.get("申请内容") or {}),
            "搜索条件": dict(payload.get("搜索条件") or {
                "所属林区": payload.get("所属林区", ""),
                "可出勤时段": payload.get("可出勤时段", ""),
                "需求人数": required,
            }),
            "备注说明": payload.get("备注说明", ""),
        }
        return entry

    def hold_request(self, request_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """暂领：经办号保留岗位候选和原火点要求，但明确不是正式出发资格。"""
        with store.edit_modules((REQUEST, PATROL)) as snapshots:
            entry = next((row for row in snapshots[REQUEST] if row.get("id") == request_id), None)
            if entry is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            try:
                return self._hold(entry, payload, snapshots)
            except _Rollback as exc:
                return {"ok": False, "message": str(exc)}

    def _validate_hold(self, team_id: Any, members: list[str], period: str,
                       forest: str, required: int, snapshots: dict[str, list[dict[str, Any]]],
                       exclude_id: int | None) -> dict[str, Any]:
        """暂领前置校验，不写数据；失败抛 _Rollback，保证调用方先校验后改动、整体回滚。"""
        teams = snapshots[PATROL]
        requests = snapshots[REQUEST]
        team = next((row for row in teams if row.get("id") == team_id), None)
        if team is None:
            raise _Rollback("候选队伍不存在，无法暂领")
        if forest and forest not in str(team.get("所属林区") or ""):
            raise _Rollback(f"队伍 {team.get('队伍编号')} 不属于{forest}，暂领被拒")
        if not periods_overlap(period, str(team.get("可出勤时段") or "")):
            raise _Rollback(f"队伍 {team.get('队伍编号')} 本班（{period}）不可出勤")
        if team.get("休整确认") or team.get("status") == "休整中":
            raise _Rollback(f"队伍 {team.get('队伍编号')} 已确认休整，不能暂领")
        roster = team_roster(team)
        unknown = [name for name in members if name not in roster]
        if unknown:
            raise _Rollback(f"队员不属于 {team.get('队伍编号')} 名册：{'、'.join(unknown)}")
        if required and len(members) != required:
            raise _Rollback(f"需求 {required} 人，本次勾选 {len(members)} 人，人数不符")
        conflicts = []
        for name in members:
            holders = member_holders(requests, team_id, name, period, exclude_id=exclude_id)
            for holder in holders:
                conflicts.append({
                    "member": name,
                    "经办号": holder.get("经办号"),
                    "申请席位": holder.get("申请席位"),
                    "申请状态": holder.get("申请状态"),
                })
        if conflicts:
            raise _Rollback("候选队员已被其他申请占用，暂领未生效："
                            + "；".join(f"{c['member']}→{c['经办号']}（{c['申请状态']}）" for c in conflicts))
        return team

    def _hold(self, entry: dict[str, Any], payload: dict[str, Any],
              snapshots: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        teams = snapshots[PATROL]
        team_id = payload.get("候选队伍ID", entry.get("候选队伍ID"))
        members = list(payload.get("候选队员") or entry.get("候选队员") or [])
        period = str(payload.get("可出勤时段") or entry.get("可出勤时段") or "")
        required = int(payload.get("需求人数") or entry.get("需求人数") or 0)
        forest = str(payload.get("所属林区") or entry.get("所属林区") or "")

        team = self._validate_hold(team_id, members, period, forest, required,
                                   snapshots, entry.get("id"))

        entry["候选队伍ID"] = team_id
        entry["候选队伍"] = team.get("队伍编号")
        entry["候选队员"] = members
        entry["可出勤时段"] = period
        entry["申请状态"] = "暂领"
        entry["status"] = "暂领"
        entry["占用归属"] = f"{entry.get('申请席位') or '未登记席位'}经{entry['经办号']}暂领保留"
        entry["挂起原因"] = []
        return {
            "ok": True,
            "entry": entry,
            "message": (
                f"暂领成功，经办号 {entry['经办号']} 已保留 {team.get('队伍编号')} "
                f"{len(members)} 名队员的岗位候选；暂领不是正式出发资格，仍需确认后才能发令"
            ),
        }

    # -------------------------------------------------- 写：资格确认 ----
    def confirm_request(self, request_id: int) -> dict[str, Any]:
        """确认：把暂领转成正式出发资格；被他人占用则挂起并查明能否继续等同一候选。"""
        with store.edit_modules((REQUEST, PATROL)) as snapshots:
            rows = snapshots[REQUEST]
            entry = next((row for row in rows if row.get("id") == request_id), None)
            if entry is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            if entry.get("申请状态") not in ("暂领", "确认挂起"):
                return {"ok": False,
                        "message": f"申请当前为「{entry.get('申请状态')}」，只有暂领或挂起申请可以确认资格"}
            team_id = entry.get("候选队伍ID")
            period = str(entry.get("可出勤时段") or "")
            blockers = []
            for name in entry.get("候选队员") or []:
                for holder in member_holders(rows, team_id, name, period, exclude_id=entry["id"]):
                    blockers.append({
                        "member": name,
                        "经办号": holder.get("经办号"),
                        "申请席位": holder.get("申请席位"),
                        "申请状态": holder.get("申请状态"),
                        "关联火情": holder.get("关联火情"),
                    })
            if blockers:
                entry["申请状态"] = "确认挂起"
                entry["status"] = "确认挂起"
                entry["挂起原因"] = blockers
                waiting = self._waiting_feasibility(entry, snapshots)
                return {
                    "ok": False,
                    "suspended": True,
                    "entry": entry,
                    "blockers": blockers,
                    "waiting": waiting,
                    "message": "确认响应已挂起：候选队员仍被其他申请占用，系统已查明继续等待同一候选的可行性",
                }
            entry["申请状态"] = "已确认"
            entry["status"] = "已确认"
            entry["占用归属"] = f"{entry.get('申请席位') or '未登记席位'}经{entry['经办号']}确认取得出发资格"
            entry["挂起原因"] = []
            return {
                "ok": True,
                "entry": entry,
                "message": f"经办号 {entry['经办号']} 已确认，取得正式出发资格，可以办理发单",
            }

    def _waiting_feasibility(self, entry: dict[str, Any],
                             snapshots: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        """查明挂起申请能不能继续等同一候选：看占用方是谁、同队还有没有空额、候补队情况。"""
        team_id = entry.get("候选队伍ID")
        period = str(entry.get("可出勤时段") or "")
        required = int(entry.get("需求人数") or 0)
        teams = snapshots[PATROL]
        requests = snapshots[REQUEST]
        team = next((row for row in teams if row.get("id") == team_id), None)
        blockers = []
        free_members: list[str] = []
        if team is not None:
            for name in team_roster(team):
                holders = member_holders(requests, team_id, name, period, exclude_id=entry["id"])
                if holders:
                    holder = holders[0]
                    blockers.append({
                        "member": name,
                        "经办号": holder.get("经办号"),
                        "申请席位": holder.get("申请席位"),
                        "申请状态": holder.get("申请状态"),
                    })
                else:
                    free_members.append(name)
        # 暂领可以被对方取消/退回而释放；已确认/已发单在撤回前不会释放。
        hard_holders = [b for b in blockers if b["申请状态"] in ("已确认", "已发单")]
        can_keep_waiting = not hard_holders
        alternatives = self.screen_teams(
            forest=str(entry.get("所属林区") or ""), period=period, required=required)
        alternative_teams = [
            {"team_id": item["team_id"], "队伍编号": item["队伍编号"], "remaining_slots": item["remaining_slots"]}
            for item in alternatives["available"]
            if item["team_id"] != team_id and item["enough_for_request"]
        ]
        return {
            "can_keep_waiting": can_keep_waiting,
            "reason": ("占用方仅为暂领，对方取消或被拒后名额会释放，可以继续等待同一候选"
                       if can_keep_waiting
                       else "占用方已确认或已发单，撤回前不会释放，继续等待同一候选不可行，建议凭原申请改派"),
            "blocked_members": blockers,
            "free_members_in_team": free_members,
            "alternative_teams": alternative_teams,
        }

    def waiting_feasibility(self, request_id: int, *, team_id: int | None = None,
                           members: list[str] | None = None) -> dict[str, Any]:
        """挂起/等待复查：同一候选现在能不能继续等、有哪些候补队。

        草稿可能还没选定候选，允许调用方带上候选页里正关注的队伍与队员来查明。
        """
        with store.edit_modules((REQUEST, PATROL)) as snapshots:
            entry = next((row for row in snapshots[REQUEST] if row.get("id") == request_id), None)
            if entry is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            if team_id is not None:
                entry = dict(entry)
                entry["候选队伍ID"] = team_id
                if members:
                    entry["候选队员"] = list(members)
            waiting = self._waiting_feasibility(entry, snapshots)
            waiting["ok"] = True
            waiting["entry_status"] = entry.get("申请状态")
            return waiting

    # -------------------------------------------------- 写：改派重选 ----
    def reselect_request(self, request_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """从原申请重新打开：保留搜索条件与申请内容，重选另一队，生成新申请。

        原申请若仍占着人（暂领/挂起），先释放并标记「已改派」；占用归属留痕可审计。
        """
        with store.edit_modules((REQUEST, PATROL)) as snapshots:
            rows = snapshots[REQUEST]
            source = next((row for row in rows if row.get("id") == request_id), None)
            if source is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            if source.get("申请状态") in RELEASED_STATUSES or source.get("申请状态") == "已发单":
                return {"ok": False, "message": f"原申请已处于「{source.get('申请状态')}」，不能再改派"}
            new_payload = {
                "关联火情": source.get("关联火情"),
                "所属林区": source.get("所属林区"),
                "可出勤时段": payload.get("可出勤时段") or source.get("可出勤时段"),
                "需求人数": source.get("需求人数"),
                "申请席位": payload.get("申请席位") or source.get("申请席位"),
                "候选队伍ID": payload.get("候选队伍ID"),
                "候选队员": payload.get("候选队员") or [],
                "原申请编号": source.get("经办号"),
                "申请内容": dict(source.get("申请内容") or {}),
                "搜索条件": dict(source.get("搜索条件") or {}),
                "备注说明": f"由原申请 {source.get('经办号')} 重新打开后改派",
            }
            new_entry = self._new_draft(rows, new_payload)
            # 先在当前快照上完成全部暂领校验，再落任何状态改动；失败整体回滚。
            try:
                self._validate_hold(
                    new_payload.get("候选队伍ID"),
                    list(new_payload.get("候选队员") or []),
                    str(new_payload.get("可出勤时段") or ""),
                    str(new_payload.get("所属林区") or ""),
                    int(new_payload.get("需求人数") or 0),
                    snapshots,
                    exclude_id=new_entry["id"],
                )
            except _Rollback as exc:
                return {"ok": False, "message": str(exc)}
            rows.append(new_entry)
            if source.get("申请状态") not in RELEASED_STATUSES and source.get("申请状态") != "已发单":
                # 草稿/暂领/挂起统一留痕为已改派：搜索条件与申请内容已由新申请接续。
                source["申请状态"] = "已改派"
                source["status"] = "已改派"
                source["占用归属"] = f"已改派至新申请 {new_entry['经办号']}，原候选占用释放"
            result = self._hold(new_entry, new_payload, snapshots)
            if not result["ok"]:
                return result
            return {
                "ok": True,
                "entry": result["entry"],
                "source_request": source,
                "message": (f"已按原搜索条件重开申请并改派：新经办号 {new_entry['经办号']}，"
                            f"原申请 {source.get('经办号')} 标记已改派、占用已释放"),
            }

    # -------------------------------------------------- 写：发单 ----
    def issue_order(self, request_id: int) -> dict[str, Any]:
        """拿筛选产生的候选资格办理发单，生成扑救调度指令。"""
        with store.edit_modules((REQUEST, ORDER, PATROL)) as snapshots:
            entry = next((row for row in snapshots[REQUEST] if row.get("id") == request_id), None)
            if entry is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            if entry.get("申请状态") != "已确认":
                return {"ok": False,
                        "message": f"申请为「{entry.get('申请状态')}」，只有已确认资格才能发单，暂领经办号不能直接发令"}
            # 发单前最后复核一次占用，防止确认后到发单之间名额被挤占。
            for name in entry.get("候选队员") or []:
                holders = member_holders(snapshots[REQUEST], entry.get("候选队伍ID"),
                                         name, str(entry.get("可出勤时段") or ""),
                                         exclude_id=entry["id"])
                if holders:
                    return {"ok": False,
                            "message": f"发单复核失败：{name} 已被 {holders[0].get('经办号')} 占用"}
            order_rows = snapshots[ORDER]
            order_id = max((int(row.get("id", 0)) for row in order_rows), default=0) + 1
            order = {
                "id": order_id,
                "status": "已调度",
                "pending": True,
                "abnormal": False,
                "关联火情": entry.get("关联火情", ""),
                "调度队伍": f"{entry.get('候选队伍')}（{entry.get('经办号')}）",
                "调度人数": f"{len(entry.get('候选队员') or [])}人",
                "携带装备": "",
                "出发时间": "",
                "到达时间": "",
                "指挥长": entry.get("申请席位", ""),
                "备注说明": f"由调度申请 {entry.get('经办号')} 核验资格后发单",
                "_cross_refs": {"patrol_team": [entry.get("候选队伍ID")],
                                "dispatch_request": [entry["id"]]},
                "来源申请ID": entry["id"],
                "来源经办号": entry.get("经办号"),
            }
            order_rows.append(order)
            entry["申请状态"] = "已发单"
            entry["status"] = "已发单"
            entry["关联指令"] = f"DO-{order_id:04d}"
            entry["占用归属"] = f"已随指令 {entry['关联指令']} 正式占用，归属{entry.get('申请席位')}"
            team = next((row for row in snapshots[PATROL]
                         if row.get("id") == entry.get("候选队伍ID")), None)
            if team is not None and team.get("status") != "休整中":
                team["status"] = "执勤中"
            return {"ok": True, "entry": entry, "order": order,
                    "message": f"已凭 {entry['经办号']} 的确认资格开出调度指令 {entry['关联指令']}"}

    # -------------------------------------------------- 写：退回换队 ----
    def return_team(self, request_id: int, *, remark: str = "") -> dict[str, Any]:
        """巡护队返回人力占用：释放队员，申请标记已退回，火点仍可凭原条件继续换队。"""
        with store.edit_modules((REQUEST, ORDER, PATROL)) as snapshots:
            entry = next((row for row in snapshots[REQUEST] if row.get("id") == request_id), None)
            if entry is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            if entry.get("申请状态") not in ("已确认", "已发单"):
                return {"ok": False, "message": f"申请为「{entry.get('申请状态')}」，暂无实际占用可退回"}
            previous = entry.get("申请状态")
            entry["申请状态"] = "已退回"
            entry["status"] = "已退回"
            entry["占用归属"] = f"队伍已返回，人力占用释放；火点 {entry.get('关联火情')} 可继续换队"
            entry["备注说明"] = (entry.get("备注说明") or "") + (f"｜退回说明：{remark}" if remark else "")
            order = None
            for row in snapshots[ORDER]:
                if row.get("来源申请ID") == entry["id"]:
                    row["status"] = "已撤回"
                    row["pending"] = False
                    order = row
                    break
            team = next((row for row in snapshots[PATROL]
                         if row.get("id") == entry.get("候选队伍ID")), None)
            if team is not None and team.get("status") == "执勤中":
                team["status"] = "已组建"
            return {"ok": True, "entry": entry, "order": order, "previous_status": previous,
                    "message": "巡护队已返回，占用已释放；该火点可按原搜索条件重新筛选并办理新申请"}

    def cancel_request(self, request_id: int) -> dict[str, Any]:
        with store.edit_modules((REQUEST,)) as snapshots:
            entry = next((row for row in snapshots[REQUEST] if row.get("id") == request_id), None)
            if entry is None:
                return {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}
            if entry.get("申请状态") in ("已发单", "已退回", "已改派", "已取消"):
                return {"ok": False, "message": f"申请为「{entry.get('申请状态')}」，不能取消"}
            previous = entry.get("申请状态")
            entry["申请状态"] = "已取消"
            entry["status"] = "已取消"
            entry["占用归属"] = "已取消，候选保留释放" if previous == "暂领" else "已取消"
            return {"ok": True, "entry": entry, "message": f"申请 {entry.get('经办号')} 已取消"}

    # -------------------------------------------------- 写：休整结束 ----
    def end_rest(self, team_id: int) -> dict[str, Any]:
        """候补队休整结束：解除休整确认，重新进入本班可用选项。"""
        with store.edit_modules((PATROL,)) as snapshots:
            team = next((row for row in snapshots[PATROL] if row.get("id") == team_id), None)
            if team is None:
                return {"ok": False, "message": f"队伍 {team_id} 不存在或已归档"}
            if not team.get("休整确认") and team.get("status") != "休整中":
                return {"ok": False, "message": f"队伍 {team.get('队伍编号')} 当前不在休整状态"}
            team["休整确认"] = False
            team["status"] = "已组建"
            return {"ok": True, "team": team,
                    "message": f"队伍 {team.get('队伍编号')} 休整结束，已重新进入可筛选名单"}


class _Rollback(Exception):
    """事务内校验失败：抛出后由 with 块回滚整个跨模块写入。"""
