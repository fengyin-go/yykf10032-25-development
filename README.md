# 设备运维协作台

巡检员、设备主管和维修班组协同制定巡检计划、记录巡检结果、上报设备故障并跟踪维修进度。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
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
| 设备台账 | `equipment` | 设备 | 设备编号、设备名称、规格型号 |
| 巡检计划 | `patrol_plan` | 计划单 | 巡检区域、巡检周期、负责班组 |
| 巡检任务 | `patrol_task` | 任务单 | 关联计划、巡检设备、任务日期 |
| 巡检记录 | `check_result` | 巡检记录 | 关联任务、巡检项目、检查结果 |
| 故障上报 | `fault_report` | 故障单 | 故障设备、故障现象、发现时间 |
| 维修派单 | `repair_order` | 维修单 | 关联故障、维修班组、维修人员 |
| 配件管理 | `spare_part` | 配件 | 配件编号、配件名称、适用设备 |
| 巡检路线 | `patrol_route` | 路线 | 路线名称、覆盖区域、巡检点位 |
| 仪表抄录 | `meter_reading` | 抄表单 | 仪表编号、安装位置、上次读数、换表标记、起读凭据号、统计区间 |
| 换表起读凭据 | `meter_handover` | 换表起读凭据 | 凭据编号、旧表交接读数、新表起读、统计区间 |
| 设备校准 | `calibration` | 校准单 | 设备编号、校准项目、标准值 |
| 安全检查 | `safety_check` | 检查单 | 检查区域、检查项目、检查结果 |
| 能耗分析 | `energy_usage` | 能耗记录 | 设备编号、用电度数、用气立方、起读凭据号、起读确认状态、财务结转状态 |
| 加班管理 | `overtime_work` | 加班单 | 申请人、加班事由、加班日期 |
| 工具借用 | `tools_borrow` | 借用单 | 工具名称、工具编号、借用人员 |
| 外委修理 | `external_repair` | 委外单 | 委外设备、故障描述、委外厂商 |
| 巡检标准 | `check_standard` | 标准单 | 标准名称、适用设备、检查项目 |
| 值班日志 | `patrol_log` | 日志 | 值班日期、值班人员、本班事项 |
| 人员培训 | `training` | 培训记录 | 培训主题、培训对象、培训日期 |
| 设备调拨 | `equip_transfer` | 调拨单 | 设备编号、调出部门、调入部门 |
| 保养记录 | `maintain_record` | 保养单 | 设备编号、保养类型、保养内容 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块在 `backend/app/services/<模块>.py` 中维护领域逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 换表起读与能耗结转规则

- 普通抄表单仍要求「上次读数」；换表新表（`换表标记=换表`）缺起读允许登记，空起读统一规整为 `null` 表示「未知」，与真实填写的 `0` 严格区分（见 `app/services/metering.py`）。
- 未知起读不能用 `0` 代算：`实用度数 = 本次读数 - 起读`，起读未知时结果留空，不具备可计算/签认资格；真实起读 `0` 照常计算（如 140 − 0 = 140）。
- 换表交接由 `meter_handover` 出具起读凭据：旧表交接读数（如 60 度）已审核即可先结转；新表起读迟到时凭据保持「待补起读」，空值补录会被拒绝，补录后沿用原统计区间续办，不另开统计区间。
- 能耗签认必须读到起读凭据号；起读未知的用量不得正式签认，也不会因异常标记把本次读数（如 140）当成已签异常用量。
- 财务可在月账前调用 `GET /api/energy_usage/finance-check` 核对结转资格，`GET /api/energy_usage/period-summary?period=2026-11` 返回同统计期全期合计与待补起读表段。
