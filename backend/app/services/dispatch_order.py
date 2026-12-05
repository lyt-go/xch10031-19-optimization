"""扑救调度领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class DispatchOrderService(BaseModuleService):
    MODULE = "dispatch_order"
    ENTITY = "调度指令"
    OPERATION_TERM = "下达指令"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联火情", "调度队伍", "调度人数", "携带装备", "出发时间", "到达时间", "指挥长", "备注说明"]
    REQUIRED_FIELDS = ["关联火情", "调度队伍", "调度人数"]
    STATUS_ORDER = ["待调度", "已调度", "出发途中", "已到达", "已撤回"]
    ACTION_RULES = {"下达指令": "已调度", "确认出发": "出发途中", "确认到达": "已到达", "撤回队伍": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回队伍"]

    def _run_action(self, entry_id: int, action: str):
        # 撤回由调度申请发单产生的指令时，同步释放人力占用，让火点能继续换队。
        if action == "撤回队伍":
            with store.edit_modules((self.MODULE, "dispatch_request", "patrol_team")) as snapshots:
                entry, message = super()._run_action(entry_id, action)
                if entry is None:
                    return None, message
                source_id = entry.get("来源申请ID")
                if source_id is not None:
                    for request in snapshots["dispatch_request"]:
                        if request.get("id") == source_id and request.get("申请状态") == "已发单":
                            request["申请状态"] = "已退回"
                            request["status"] = "已退回"
                            request["占用归属"] = (
                                f"随指令撤回释放人力；火点 {request.get('关联火情')} 可继续换队"
                            )
                    team_refs = entry.get("_cross_refs", {}).get("patrol_team", [])
                    for team in snapshots["patrol_team"]:
                        if team.get("id") in team_refs and team.get("status") == "执勤中":
                            team["status"] = "已组建"
                return entry, message
        return super()._run_action(entry_id, action)
