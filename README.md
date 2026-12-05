# 林火防控指挥调度系统

瞭望员、巡护队员和指挥长共同管理森林火险监测预警和扑救调度，记录火情信息和队伍部署，核验火险等级后发布禁火令并启动扑救响应。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/SchedulingView.vue     调度资格核验工作台（筛选/暂领/确认/改派/发单/退回）
│   ├── src/data/modules.ts              业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/scheduling.py 调度资格核验专用接口（/api/scheduling/*）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/scheduling.py 名额筛选、暂领/确认、改派、发单与退回的资格链
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库、示例数据与跨模块事务
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 瞭望塔登记 | `watchtower_reg` | 塔台档案 | 塔台编号、所在林区、经纬坐标 |
| 火险等级 | `fire_risk` | 等级评估 | 评估区域、气象因素、植被干燥度 |
| 巡护队伍 | `patrol_team` | 队伍档案 | 队伍编号、所属林区、队伍人数 |
| 值守记录 | `duty_watch` | 值班日志 | 值班人员、值守塔台、班次时段 |
| 火情报告 | `fire_report` | 火情档案 | 发现时间、火点位置、火势描述 |
| 扑救调度 | `dispatch_order` | 调度指令 | 关联火情、调度队伍、调度人数 |
| 调度申请 | `dispatch_request` | 资格核验 | 经办号、候选队伍/队员、申请状态、占用归属、原申请编号 |
| 隔离带开设 | `fireline_build` | 开设记录 | 关联火情、开设位置、隔离带宽度 |
| 装备使用 | `equipment_use` | 装备档案 | 装备名称、装备类型、存放地点 |
| 航空巡护 | `aerial_patrol` | 飞行任务 | 任务编号、巡护区域、飞行路线 |
| 禁火令发布 | `fireban_issue` | 禁火令 | 令号、发布区域、禁止行为 |
| 培训演练 | `training_exercise` | 演练记录 | 演练名称、演练类型、参与单位 |
| 气象站监测 | `weather_station` | 气象数据 | 监测站点、气温、风速 |
| 过火评估 | `burn_area` | 评估档案 | 关联火情、过火面积、林木损失 |
| 灾后恢复 | `rehab_plan` | 恢复方案 | 关联火情、恢复区域、恢复措施 |
| 宣传行动 | `propaganda_camp` | 宣传活动 | 活动主题、宣传方式、覆盖村组 |
| 违规记录 | `violate_record` | 查处档案 | 违规行为、违规地点、违规人员 |
| 志愿者队伍 | `volunteer_team` | 志愿档案 | 队伍名称、负责人、队伍人数 |
| 经费支出 | `fund_expend` | 经费台账 | 支出项目、资金来源、预算金额 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 调度资格核验

队伍报名（筛选）与扑救指令发出之间，由「调度资格核验」接续，前端入口在导航的
**调度资格核验** 页，后端接口统一挂在 `/api/scheduling/*`（见
`app/routers/scheduling.py` 与 `app/services/scheduling.py`）。

资格链与规则：

- **筛选**：按所属林区 + 可出勤时段查询，非本班（时段不重叠）和已确认休整的队伍进入
  「已剔除」名单；可选队伍逐人返回本班剩余名额、占用方经办号。
- **暂领**：候选页提交后发经办号（如 `SQ-20261205-001`），保留岗位候选与原火点要求，
  但只是候选保留，**不是正式出发资格**，不能直接发令。
- **确认**：暂领经确认才取得出发资格。若候选队员仍被其他申请占用，确认响应挂起
  （状态 `确认挂起`），并查明能否继续等待同一候选——占用方仅暂领可等、已确认/已发单则建议改派；
  阻塞释放后挂起申请可重新确认。
- **改派**：从原申请重新打开，保留原搜索条件与申请内容，重选另一队生成新申请并关联原经办号；
  候补队休整结束后可凭原条件重新被检索到。
- **发单/退回**：仅已确认资格能办理发单，生成扑救调度指令；队伍返回人力占用后申请标记
  「已退回」、联动撤回指令并释放名额，火点可回到筛选继续换队。
- **并发安全**：人员×时段占用统一从处于 `暂领/已确认/已发单` 的申请实时计算；写操作走
  `store.edit_modules` 跨模块事务（`BEGIN IMMEDIATE` 串行化），同一时段同一人员不会被两张指令批准。

后端测试：`backend/tests/test_scheduling.py`（服务层 69 项场景）与
`backend/tests/e2e_http.py`（经 HTTP 的端到端叙事场景，需先启动后端与前端代理）。
