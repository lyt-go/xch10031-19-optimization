"""调度资格核验路由：在队伍报名筛选与扑救指令发出之间接续资格核验。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.schemas import (
    HoldPayload,
    RequestCreatePayload,
    ReselectPayload,
    ReturnPayload,
    ScreenPayload,
)
from app.services.dispatch_request import DispatchRequestService
from app.services.scheduling import SchedulingService

router = APIRouter(prefix="/api/scheduling", tags=["调度资格核验"])

scheduling = SchedulingService()
requests_service = DispatchRequestService()


@router.post("/screen")
def screen_teams(payload: ScreenPayload) -> dict:
    """按所属林区和可出勤时段筛选：剔除非本班/已休整队伍，返回本班剩余名额。"""
    return scheduling.screen_teams(
        forest=payload.forest,
        period=payload.period,
        required=payload.required,
        team_id=payload.team_id,
    )


@router.get("/teams/{team_id}/members")
def team_members(team_id: int, period: str = Query(...)) -> dict:
    """候选页：逐人查明本班能否出勤、被哪份申请占用。"""
    return scheduling.team_members(team_id, period)


@router.get("/occupancy")
def occupancy_ledger(team_id: int | None = Query(default=None),
                     period: str | None = Query(default=None)) -> dict:
    """人员×时段占用台账：核对两次申请的实际占用归属。"""
    return scheduling.occupancy_ledger(team_id=team_id, period=period)


@router.get("/requests")
def list_requests() -> dict:
    """调度申请全量列表（含草稿、暂领、挂起与各终态），保留调度员手里的申请内容。"""
    rows = requests_service.list_entries(page=1, size=1_000_000)[0]
    return {"items": rows, "total": len(rows)}


@router.get("/requests/{request_id}")
def get_request(request_id: int) -> dict:
    entry = requests_service.get_entry(request_id)
    return entry or {"ok": False, "message": f"调度申请 {request_id} 不存在或已归档"}


@router.post("/requests")
def create_request(payload: RequestCreatePayload) -> dict:
    """登记申请（保存原搜索条件与申请内容）；带候选时直接走暂领校验。"""
    return scheduling.create_request(payload.model_dump())


@router.post("/requests/{request_id}/hold")
def hold_request(request_id: int, payload: HoldPayload) -> dict:
    """暂领：发经办号、保留岗位候选与原火点要求，但不具备正式出发资格。"""
    return scheduling.hold_request(request_id, payload.model_dump())


@router.post("/requests/{request_id}/confirm")
def confirm_request(request_id: int) -> dict:
    """确认资格：占用未释放则挂起响应，并查明继续等待同一候选是否可行。"""
    return scheduling.confirm_request(request_id)


@router.get("/requests/{request_id}/waiting")
def waiting_feasibility(request_id: int,
                        team_id: int | None = Query(default=None),
                        members: list[str] | None = Query(default=None)) -> dict:
    """挂起复查：同一候选现在能不能继续等、有哪些候补队。"""
    return scheduling.waiting_feasibility(request_id, team_id=team_id, members=members)


@router.post("/requests/{request_id}/reselect")
def reselect_request(request_id: int, payload: ReselectPayload) -> dict:
    """从原申请重新打开：保留原搜索条件和申请内容，重选另一队生成新申请。"""
    return scheduling.reselect_request(request_id, payload.model_dump())


@router.post("/requests/{request_id}/issue-order")
def issue_order(request_id: int) -> dict:
    """凭已确认资格办理发单，生成扑救调度指令。"""
    return scheduling.issue_order(request_id)


@router.post("/requests/{request_id}/return")
def return_team(request_id: int, payload: ReturnPayload) -> dict:
    """巡护队返回：释放人力占用，火点可回到筛选继续换队。"""
    return scheduling.return_team(request_id, remark=payload.remark)


@router.post("/requests/{request_id}/cancel")
def cancel_request(request_id: int) -> dict:
    return scheduling.cancel_request(request_id)


@router.post("/teams/{team_id}/end-rest")
def end_rest(team_id: int) -> dict:
    """候补队休整结束：重新进入原搜索条件的可用名单。"""
    return scheduling.end_rest(team_id)
