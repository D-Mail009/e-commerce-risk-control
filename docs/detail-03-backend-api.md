# docs/detail-03-backend-api.md

## 目录

- [0. 路由层通用约定与 9 个路由模块](#0-路由层通用约定与-9-个路由模块)
  - [0.1 通用约定](#01-通用约定)
  - [0.2 9 个模块与 37 个接口总表](#02-9-个模块与-37-个接口总表)
- [1. `api/auth.py` — 认证与会话（API-01 ~ API-03）](#1-apiauthpy--认证与会话api-01--api-03)
- [2. `api/ingest.py` — 事件接入（API-04）](#2-apiingestpy--事件接入api-04)
- [3. `api/cases.py` — 审核工作台（API-05 ~ API-14）](#3-apicasespy--审核工作台api-05--api-14)
- [4. `api/simulate.py` — 事件仿真（API-15 ~ API-16）](#4-apisimulatepy--事件仿真api-15--api-16)
- [5. `api/dashboard.py` — 态势大盘（API-17 ~ API-18）](#5-apidashboardpy--态势大盘api-17--api-18)
- [6. `api/rules.py` — 规则与阈值（API-19 ~ API-26）](#6-apirulespy--规则与阈值api-19--api-26)
- [7. `api/lists.py` — 黑白灰名单（API-27 ~ API-32）](#7-apilistspy--黑白灰名单api-27--api-32)
- [8. `api/audit.py` — 审计日志中心（API-33 ~ API-35）](#8-apiauditpy--审计日志中心api-33--api-35)
- [9. `api/system.py` — 系统与账号配置（API-36 ~ API-37）](#9-apisystempy--系统与账号配置api-36--api-37)
- [10. 路由层 Pydantic 请求模型汇总](#10-路由层-pydantic-请求模型汇总)
- [11. 自检表与偏差 / 缺口记录](#11-自检表与偏差--缺口记录)
- [12. 上游同步修订（detail-01 / detail-02）](#12-上游同步修订detail-01--detail-02)

---

## 0. 路由层通用约定与 9 个路由模块

### 0.1 通用约定

1. **统一前缀与路由器定义**：所有接口在 `main.py` 中通过 `ROUTER_SPECS` 统一以 `prefix="/api"` 注册，路由文件内部路径**不带** `/api`。每个路由文件模块级仅声明 `router = APIRouter()`（**不写 `prefix`、不写 `tags`**，`tags` 由 `main.py` 统一传入）。
2. **同步函数约束**：所有路由函数一律使用普通 `def`，**严禁**使用 `async def`。文件上传接口（API-31）使用同步 `file.file.read()` 读取字节流，不使用 `await file.read()`。
3. **单向分层约束**：`api/*` 层只允许 import `fastapi`、`pydantic`、`typing`、`api.deps`、`core.response`、`core.exceptions` 以及对应的 `services/*` 模块；**严禁**直接 import `repositories/*` 或 `core.database`。
4. **统一响应信封**：除 API-32（CSV 模板下载）直接返回 `Response` 文件流外，其余 36 个接口一律返回 `ok(service_return, request_id)`（来自 `core.response.ok`）。失败时统一由全局异常处理器输出标准 JSON 错误信封。
5. **`request_id` 透传口径**：通过 `request_id: str = Depends(get_request_id)` 获取请求链路 ID，并显式传递给需要写审计或透传追踪的 service（API-04、API-10 ~ 14、API-21、API-22、API-23、API-26、API-28、API-29、API-30、API-31）；纯只读接口仅在组装 `ok(data, request_id)` 时使用 `request_id`，不传入 service。
6. **实时权限校验**：角色校验通过 `Depends(require_roles(...))` 或 `Depends(get_current_user)` 完成，角色与账号状态以数据库实时查询值为准。越权访问统一返回 HTTP 403 与业务错误码 `30201`。严格隔离角色边界：`admin` 无策略/名单/规则/案件权限，`strategist` 无案件权限。
7. **枚举与参数校验分层**：Pydantic 校验失败抛出的 `RequestValidationError` 会由 `main.py` 的异常处理器统一转为 `10001`。因此，所有枚举类字段在 Pydantic 请求模型中**一律声明为 `str`（不使用 `Literal`）**，交由 service 层校验并在非法时抛出 `10002`（同理，API-23 的 `enabled` 字段声明为 `Any`，避免非法布尔值被 Pydantic 拦成 `10001`）。
8. **路径参数命名**：契约文档中写作 `{id}` 的占位符，在路由函数形参中取语义名（`rule_id` / `entry_id` / `audit_id`），路径模板相应写作 `/rules/{rule_id}`、`/lists/{entry_id}`、`/audit-logs/{audit_id}`（FastAPI 要求路径占位名与函数形参同名，URL 形态与契约等价）；`{case_no}` 保持 `case_no`。`audit_id`、`rule_id`、`entry_id` 类型注解为 `int`，非法非数字路径由 FastAPI 校验转为 `10001`。
9. **路由注册顺序（静态段优先）**：静态路径必须声明在同前缀动态路径之前。`api/audit.py` 中 API-35（`GET /audit-logs/verify`）必须写在 API-34（`GET /audit-logs/{audit_id}`）之前；`api/lists.py` 中 API-31（`POST /lists/import`）与 API-32（`GET /lists/import-template`）必须写在 `/lists/{entry_id}` 相关路由（API-29、API-30）之前。

### 0.2 9 个模块与 37 个接口总表

| API 编号 | 模块文件 | tags | Method & Path | 角色 | 路由函数 | 请求模型 | 调用 service | 返回 data 摘要 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| API-01 | `api/auth.py` | 认证与会话 | `POST /auth/login` | 公开 | `login` | `LoginRequest` | `auth_service.login` | `token`, `expires_in`, `user` |
| API-02 | `api/auth.py` | 认证与会话 | `POST /auth/logout` | 已登录 | `logout` | 无 | `auth_service.logout` | `logged_out` |
| API-03 | `api/auth.py` | 认证与会话 | `GET /auth/me` | 已登录 | `me` | 无 | `auth_service.me` | `user_id`, `username`, `display_name`, `role`, `status` |
| API-04 | `api/ingest.py` | 事件接入 | `POST /events/ingest` | 已登录 | `ingest_event` | `dict[str, Any]` | `ingest_service.ingest_event` | `event_no`, `decision`, `risk_score`, `case_no`, `idempotent_replay` 等 |
| API-05 | `api/cases.py` | 审核工作台 | `GET /cases` | `reviewer` | `list_cases` | 无（Query） | `case_service.list_cases` | `list`, `total`, `page`, `page_size`, `counts` |
| API-06 | `api/cases.py` | 审核工作台 | `GET /cases/{case_no}` | `reviewer` | `get_case_detail` | 无 | `case_service.get_case_detail` | `case`, `summary`, `events`, `hit_rules`, `list_hits`, `relations`, `recovery_batches` 等 |
| API-07 | `api/cases.py` | 审核工作台 | `GET /cases/{case_no}/audit-trail` | `reviewer` | `list_case_audit_trail` | 无（Query） | `case_service.list_case_audit_trail` | `list`, `total`, `page`, `page_size` |
| API-08 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/claim` | `reviewer` | `claim_case` | `ClaimRequest` | `case_service.claim_case` | `case_no`, `status`, `round_no`, `claimed_by`, `claimed_at` |
| API-09 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/release` | `reviewer` | `release_case` | `ReleaseRequest` | `case_service.release_case` | `case_no`, `status`, `round_no` |
| API-10 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/dispose` | `reviewer` | `dispose_case` | `DisposeRequest` | `case_service.dispose_case` | `case_no`, `status`, `conclusion`, `added_blacklist`, `recovery_batch_id` |
| API-11 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/reopen` | `reviewer` | `reopen_case` | `ReopenRequest` | `case_service.reopen_case` | `case_no`, `status`, `round_no`, `last_reopen_by` |
| API-12 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/reverse` | `reviewer` | `reverse_case` | `ReverseRequest` | `case_service.reverse_case` | `case_no`, `status`, `conclusion`, `confirm_batch_id`, `recovery_batch_id` |
| API-13 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/blacklist-confirm` | `reviewer` | `confirm_blacklist` | `BlacklistConfirmRequest` | `case_service.confirm_blacklist` | `case_no`, `confirm_batch_id`, `results` |
| API-14 | `api/cases.py` | 审核工作台 | `POST /cases/{case_no}/archive` | `reviewer` | `archive_case` | `ArchiveRequest` | `case_service.archive_case` | `case_no`, `status`, `archived_at` |
| API-15 | `api/simulate.py` | 事件仿真 | `POST /simulate` | `reviewer`, `strategist` | `run_simulation` | `SimulateRunRequest` | `simulate_service.run_simulation` | `input, list_check, rule_hits, score, risk_level, decision, side_effect` |
| API-16 | `api/simulate.py` | 事件仿真 | `GET /simulate/samples` | `reviewer`, `strategist` | `list_samples` | 无（Query） | `simulate_service.list_samples` | `list`, `total`, `page`, `page_size` |
| API-17 | `api/dashboard.py` | 态势大盘 | `GET /dashboard/overview` | 已登录 | `get_overview` | 无（Query） | `dashboard_service.get_overview` | `range`, `kpi`, `trend`, `event_dist`, `top_rules` |
| API-18 | `api/dashboard.py` | 态势大盘 | `GET /dashboard/degrade` | 已登录 | `get_degrade` | 无（Query） | `dashboard_service.get_degrade` | `range`, `degrade_pass_count`, `list`, `total`, `page`, `page_size` |
| API-19 | `api/rules.py` | 规则与阈值 | `GET /rules` | `strategist` | `list_rules` | 无（Query） | `rule_service.list_rules` | `list`, `total`, `page`, `page_size` |
| API-20 | `api/rules.py` | 规则与阈值 | `GET /rules/{rule_id}` | `strategist` | `get_rule` | 无 | `rule_service.get_rule` | `rule_id`, `rule_code`, `rule_name`, `conditions`, `score`, `version` 等 |
| API-21 | `api/rules.py` | 规则与阈值 | `POST /rules` | `strategist` | `create_rule` | `RuleCreateRequest` | `rule_service.create_rule` | `rule_id`, `rule_code`, `version`, `enabled` |
| API-22 | `api/rules.py` | 规则与阈值 | `PUT /rules/{rule_id}` | `strategist` | `update_rule` | `RuleUpdateRequest` | `rule_service.update_rule` | `rule_id`, `version`, `updated_at` |
| API-23 | `api/rules.py` | 规则与阈值 | `POST /rules/{rule_id}/toggle` | `strategist` | `toggle_rule` | `RuleToggleRequest` | `rule_service.toggle_rule` | `rule_id`, `enabled`, `version` |
| API-24 | `api/rules.py` | 规则与阈值 | `GET /rules/{rule_id}/versions` | `strategist` | `list_rule_versions` | 无（Query） | `rule_service.list_rule_versions` | `list`, `total`, `page`, `page_size` |
| API-25 | `api/rules.py` | 规则与阈值 | `GET /thresholds` | `strategist` | `get_thresholds` | 无 | `rule_service.get_thresholds` | `version`, `review_threshold`, `reject_threshold`, `updated_at` |
| API-26 | `api/rules.py` | 规则与阈值 | `PUT /thresholds` | `strategist` | `update_thresholds` | `ThresholdUpdateRequest` | `rule_service.update_thresholds` | `version`, `review_threshold`, `reject_threshold`, `updated_at` |
| API-27 | `api/lists.py` | 黑白灰名单 | `GET /lists` | `strategist` | `list_entries` | 无（Query） | `list_service.list_entries` | `list`, `total`, `page`, `page_size` |
| API-28 | `api/lists.py` | 黑白灰名单 | `POST /lists` | `strategist` | `create_entry` | `ListCreateRequest` | `list_service.create_entry` | `entry_id`, `list_type`, `dimension`, `value`, `status` |
| API-29 | `api/lists.py` | 黑白灰名单 | `PUT /lists/{entry_id}` | `strategist` | `update_entry` | `ListUpdateRequest` | `list_service.update_entry` | `entry_id`, `reason`, `expire_at`, `updated_at` |
| API-30 | `api/lists.py` | 黑白灰名单 | `POST /lists/{entry_id}/remove` | `strategist` | `remove_entry` | `ListRemoveRequest` | `list_service.remove_entry` | `entry_id`, `status`, `removed_at` |
| API-31 | `api/lists.py` | 黑白灰名单 | `POST /lists/import` | `strategist` | `import_entries` | `UploadFile` | `list_service.import_entries` | `imported_count`, `entry_ids` |
| API-32 | `api/lists.py` | 黑白灰名单 | `GET /lists/import-template` | `strategist` | `download_template` | 无 | `list_service.download_template` | CSV 文件流（不套 `ok()`） |
| API-33 | `api/audit.py` | 审计日志中心 | `GET /audit-logs` | `admin` | `list_audit_logs` | 无（Query） | `audit_service.list_audit_logs` | `list`, `total`, `page`, `page_size` |
| API-34 | `api/audit.py` | 审计日志中心 | `GET /audit-logs/{audit_id}` | `admin` | `get_audit_log` | 无 | `audit_service.get_audit_log` | `audit_id`, `action_type`, `operator`, `before_snapshot`, `after_snapshot`, `entry_hash` 等 |
| API-35 | `api/audit.py` | 审计日志中心 | `GET /audit-logs/verify` | `admin` | `verify_chain` | 无 | `audit_service.verify_chain` | `valid`, `checked_count`, `broken_audit_id`, `reason` |
| API-36 | `api/system.py` | 系统与账号配置 | `GET /system/accounts` | `admin` | `list_accounts` | 无（Query） | `system_service.list_accounts` | `list`, `total`, `page`, `page_size` |
| API-37 | `api/system.py` | 系统与账号配置 | `GET /system/params` | `admin` | `get_system_params` | 无 | `system_service.get_system_params` | `response_time_budget_ms`, `feature_windows`, `merge_window_minutes`, `grey_default_days`, `graph_node_limit`, `audit_retention_days`, `fallback_policy` |

---

## 1. `api/auth.py` — 认证与会话（API-01 ~ API-03）

**路由器定义与 import 清单**

- 允许 import：`fastapi.APIRouter`、`fastapi.Depends`、`pydantic.BaseModel`、`pydantic.Field`、`api.deps.CurrentUser`、`api.deps.get_current_user`、`api.deps.get_request_id`、`core.response.ok`、`services.auth_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-01 | `POST /auth/login` | `login` | 公开（无依赖） | `LoginRequest` | `auth_service.login(body.username, body.password)` | `ok(data, request_id)` |
| API-02 | `POST /auth/logout` | `logout` | `Depends(get_current_user)` | 无 | `auth_service.logout(current_user)` | `ok(data, request_id)` |
| API-03 | `GET /auth/me` | `me` | `Depends(get_current_user)` | 无 | `auth_service.me(current_user)` | `ok(data, request_id)` |

**本文件请求模型字段表**

| 模型 | 字段 | 类型 | 必填 | 默认 | 校验约束 |
| --- | --- | --- | --- | --- | --- |
| `LoginRequest` | `username` | `str` | 是 | 无 | `min_length=1, max_length=64` |
| `LoginRequest` | `password` | `str` | 是 | 无 | `min_length=1, max_length=128` |

### API-01 `POST /auth/login`

- **路由签名**：`def login(body: LoginRequest, request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：直接解包传入 `auth_service.login(body.username, body.password)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `token`、`expires_in`、`user`（明细见 `api-contract API-01`）。
- **错误码**：`10001`（缺用户名或密码）、`30104`（用户名或密码错）、`30103`（密码正确但账号已停用）、`50001`、`50002`。

### API-02 `POST /auth/logout`

- **路由签名**：`def logout(current_user: CurrentUser = Depends(get_current_user), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：传入 `auth_service.logout(current_user)`（通过递增 `token_version` 使旧令牌失效）。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `logged_out`（明细见 `api-contract API-02`）。
- **错误码**：无特有业务码（仅通用码）。

### API-03 `GET /auth/me`

- **路由签名**：`def me(current_user: CurrentUser = Depends(get_current_user), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：传入 `auth_service.me(current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `user_id`、`username`、`display_name`、`role`、`status`（明细见 `api-contract API-03`）。
- **错误码**：无特有业务码（仅通用码；令牌失效 `30102`）。

---

## 2. `api/ingest.py` — 事件接入（API-04）

**路由器定义与 import 清单**

- 允许 import：`typing.Any`、`fastapi.APIRouter`、`fastapi.Body`、`fastapi.Depends`、`api.deps.CurrentUser`、`api.deps.get_current_user`、`api.deps.get_request_id`、`core.response.ok`、`services.ingest_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-04 | `POST /events/ingest` | `ingest_event` | `Depends(get_current_user)` | `dict[str, Any]`（`Body(...)`） | `ingest_service.ingest_event(payload, current_user, request_id)` | `ok(data, request_id)` |

**本文件请求体说明**

- 本文件不定义 Pydantic 模型。API-04 接收原始 JSON 对象 `payload: dict[str, Any] = Body(...)`，由 `ingest_service._validate_event` 统一校验五类事件（`login` / `coupon_receive` / `order_create` / `order_pay` / `after_sale_apply`）的通用字段、专属枚举与格式。

### API-04 `POST /events/ingest`

- **路由签名**：`def ingest_event(payload: dict[str, Any] = Body(...), current_user: CurrentUser = Depends(get_current_user), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：原样传入 `ingest_service.ingest_event(payload, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`。首次、重放和兜底共用契约 API-04 的字段 `event_id, event_no, event_type, event_time, biz_no, buyer_id, buyer_no, device_id, device_no, decision, current_decision, risk_score, risk_level, case_created, case_id, case_no, degraded, fault_type, idempotent_replay`。
- **错误码**：`10001`（字段缺失 / 格式非法 / 单据编号重复）、`10002`（事件类型或专属枚举非法）、`20001`（同事件号不同内容）、`20002`（买家未注册）、`20003`（关联订单不存在）、`40003`（同事件号判定中）、通用码。

---

## 3. `api/cases.py` — 审核工作台（API-05 ~ API-14）

**路由器定义与 import 清单**

- 允许 import：`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.Query`、`pydantic.BaseModel`、`pydantic.Field`、`api.deps.CurrentUser`、`api.deps.require_roles`、`api.deps.get_request_id`、`core.response.ok`、`services.case_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-05 | `GET /cases` | `list_cases` | `Depends(require_roles("reviewer"))` | 无（10 个 Query） | `case_service.list_cases(filters, page, page_size, current_user)` | `ok(data, request_id)` |
| API-06 | `GET /cases/{case_no}` | `get_case_detail` | `Depends(require_roles("reviewer"))` | 无 | `case_service.get_case_detail(case_no, current_user)` | `ok(data, request_id)` |
| API-07 | `GET /cases/{case_no}/audit-trail` | `list_case_audit_trail` | `Depends(require_roles("reviewer"))` | 无（2 个 Query） | `case_service.list_case_audit_trail(case_no, page, page_size)` | `ok(data, request_id)` |
| API-08 | `POST /cases/{case_no}/claim` | `claim_case` | `Depends(require_roles("reviewer"))` | `ClaimRequest` | `case_service.claim_case(case_no, body.round_no, current_user)` | `ok(data, request_id)` |
| API-09 | `POST /cases/{case_no}/release` | `release_case` | `Depends(require_roles("reviewer"))` | `ReleaseRequest` | `case_service.release_case(case_no, body.round_no, body.release_reason, current_user)` | `ok(data, request_id)` |
| API-10 | `POST /cases/{case_no}/dispose` | `dispose_case` | `Depends(require_roles("reviewer"))` | `DisposeRequest` | `case_service.dispose_case(case_no, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-11 | `POST /cases/{case_no}/reopen` | `reopen_case` | `Depends(require_roles("reviewer"))` | `ReopenRequest` | `case_service.reopen_case(case_no, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-12 | `POST /cases/{case_no}/reverse` | `reverse_case` | `Depends(require_roles("reviewer"))` | `ReverseRequest` | `case_service.reverse_case(case_no, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-13 | `POST /cases/{case_no}/blacklist-confirm` | `confirm_blacklist` | `Depends(require_roles("reviewer"))` | `BlacklistConfirmRequest` | `case_service.confirm_blacklist(case_no, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-14 | `POST /cases/{case_no}/archive` | `archive_case` | `Depends(require_roles("reviewer"))` | `ArchiveRequest` | `case_service.archive_case(case_no, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |

**本文件请求模型字段表**

| 模型 | 字段 | 类型 | 必填 | 默认 | 校验约束 |
| --- | --- | --- | --- | --- | --- |
| `ClaimRequest` | `round_no` | `int` | 是 | 无 | `ge=1` |
| `ReleaseRequest` | `round_no` | `int` | 是 | 无 | `ge=1` |
| `ReleaseRequest` | `release_reason` | `str \| None` | 否 | `None` | `max_length=200` |
| `BlacklistTarget` | `dimension` | `str` | 是 | 无 | 取值 `user/phone/ip/device/address`，service 校验 `10002` |
| `BlacklistTarget` | `value` | `str` | 是 | 无 | `min_length=1, max_length=255` |
| `DisposeRequest` | `round_no` | `int` | 是 | 无 | `ge=1` |
| `DisposeRequest` | `conclusion` | `str` | 是 | 无 | 取值 `manual_pass/manual_reject/manual_reject_blacklist`，service 校验 `10002` |
| `DisposeRequest` | `reason` | `str` | 是 | 无 | `min_length=2, max_length=200` |
| `DisposeRequest` | `blacklist_targets` | `list[BlacklistTarget]` | 否 | `[]` | 仅 `manual_reject_blacklist` 时 service 要求非空且 ≤ 20 项 |
| `ReopenRequest` | `round_no` | `int` | 是 | 无 | `ge=1` |
| `ReopenRequest` | `reason` | `str` | 是 | 无 | `min_length=2, max_length=255` |
| `ReverseRequest` | `round_no` | `int` | 是 | 无 | `ge=1` |
| `ReverseRequest` | `conclusion` | `str` | 是 | 无 | 取值 `manual_pass/manual_reject`，service 校验 `10002` |
| `ReverseRequest` | `reason` | `str` | 是 | 无 | `min_length=2, max_length=200` |
| `BlacklistConfirmItem` | `list_entry_id` | `int` | 是 | 无 | `ge=1` |
| `BlacklistConfirmItem` | `decision` | `str` | 是 | 无 | 取值 `keep/remove`，service 校验 `10002` |
| `BlacklistConfirmRequest` | `confirm_batch_id` | `int` | 是 | 无 | `ge=1` |
| `BlacklistConfirmRequest` | `items` | `list[BlacklistConfirmItem]` | 是 | 无 | 非空且完整覆盖候选条目由 service 校验 |
| `ArchiveRequest` | `round_no` | `int` | 是 | 无 | `ge=1` |
| `ArchiveRequest` | `reason` | `str \| None` | 否 | `None` | `max_length=255` |

### API-05 `GET /cases`

- **路由签名**：`def list_cases(quick_view: str | None = Query(None), status: str | None = Query(None), source: str | None = Query(None), risk_level: str | None = Query(None), event_type: str | None = Query(None), keyword: str | None = Query(None), trigger_time_start: str | None = Query(None), trigger_time_end: str | None = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：
  | 字段 | 类型 | 必填 | 默认 / 校验 |
  | --- | --- | --- | --- |
  | `quick_view` / `status` / `source` / `risk_level` / `event_type` / `keyword` / `trigger_time_start` / `trigger_time_end` | `str \| None` | 否 | 默认 `None`，枚举与时间范围由 service 校验 |
  | `page` | `int` | 否 | 默认 `1`，`ge=1` |
  | `page_size` | `int` | 否 | 默认 `20`，`ge=1, le=100` |
- **service 调用与参数转换**：组装 `filters = {"quick_view": quick_view, "status": status, "source": source, "risk_level": risk_level, "event_type": event_type, "keyword": keyword, "trigger_time_start": trigger_time_start, "trigger_time_end": trigger_time_end}` → `case_service.list_cases(filters, page, page_size, current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`、`counts`（明细见 `api-contract API-05`）。
- **错误码**：`10001`（分页 / 时间范围参数非法）、`10002`（枚举非法）、通用码。

### API-06 `GET /cases/{case_no}`

- **路由签名**：`def get_case_detail(case_no: str, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`case_service.get_case_detail(case_no, current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case`、`summary`、`events`、`hit_rules`、`list_hits`、`relations`、`blacklist_confirms`、`recovery_batches`（明细见 `api-contract API-06`）。
- **错误码**：`30001`（案件不存在）、通用码。

### API-07 `GET /cases/{case_no}/audit-trail`

- **路由签名**：`def list_case_audit_trail(case_no: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）；`page`（`int`，默认 `1`，`ge=1`）；`page_size`（`int`，默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`case_service.list_case_audit_trail(case_no, page, page_size)`（不传 `current_user` 与 `request_id`）。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-07`）。
- **错误码**：`30001`（案件不存在）、通用码。

### API-08 `POST /cases/{case_no}/claim`

- **路由签名**：`def claim_case(case_no: str, body: ClaimRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`case_service.claim_case(case_no, body.round_no, current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`status`、`round_no`、`claimed_by`、`claimed_at`（明细见 `api-contract API-08`）。
- **错误码**：`10001`、`30001`、`30002`（状态非 `pending_review`）、`30008`（重开案件操作人 = `last_reopen_by`）、`40001`、`40002`（并发被抢）、通用码。

### API-09 `POST /cases/{case_no}/release`

- **路由签名**：`def release_case(case_no: str, body: ReleaseRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`case_service.release_case(case_no, body.round_no, body.release_reason, current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`status`、`round_no`（明细见 `api-contract API-09`）。
- **错误码**：`10001`、`30001`、`30002`（状态非 `reviewing`）、`40001`、`40002`（非当前持有人）、通用码。

### API-10 `POST /cases/{case_no}/dispose`

- **路由签名**：`def dispose_case(case_no: str, body: DisposeRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`payload = body.model_dump()` → `case_service.dispose_case(case_no, payload, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`status`、`conclusion`、`added_blacklist`、`recovery_batch_id`（明细见 `api-contract API-10`）。
- **错误码**：`10001`（参数 / 主体归属 / 原因长度非法）、`10002`、`30001`、`30002`（状态非 `reviewing`）、`30003`（来源非 `system_review` 或 `round_no != 1`）、`40001`、`40002`（非持有人）、`40004`（同轮语义不一致）、通用码。

### API-11 `POST /cases/{case_no}/reopen`

- **路由签名**：`def reopen_case(case_no: str, body: ReopenRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`payload = body.model_dump()` → `case_service.reopen_case(case_no, payload, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`status`、`round_no`、`last_reopen_by`（明细见 `api-contract API-11`）。
- **错误码**：`10001`、`30001`、`30002`（状态非 `resolved`）、`30003`（来源非 `system_auto_reject` 或最终结论已为放行）、`30007`（已归档）、`40001`、通用码。

### API-12 `POST /cases/{case_no}/reverse`

- **路由签名**：`def reverse_case(case_no: str, body: ReverseRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`payload = body.model_dump()` → `case_service.reverse_case(case_no, payload, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`status`、`conclusion`、`confirm_batch_id`、`recovery_batch_id`（明细见 `api-contract API-12`）。
- **错误码**：`10001`（原因 / 参数非法）、`10002`（`conclusion` 非法）、`30001`、`30002`（状态非 `reviewing`）、`30003`（来源非 `system_auto_reject` 或 `round_no < 2`）、`30008`（操作人 = `last_reopen_by`）、`40001`、`40002`（非持有人）、`40004`（同轮语义不一致）、通用码。

### API-13 `POST /cases/{case_no}/blacklist-confirm`

- **路由签名**：`def confirm_blacklist(case_no: str, body: BlacklistConfirmRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`payload = body.model_dump()` → `case_service.confirm_blacklist(case_no, payload, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`confirm_batch_id`、`results`（明细见 `api-contract API-13`）。
- **错误码**：`10001`（条目未覆盖候选 / 重复 / 非法 `decision`）、`30001`、`30004`（批次不存在、非本案件、非 `reverse` 行或状态非 `pending`）、`30007`（案件已归档）、`40005`（`remove` 条目状态变化，整批拒绝）、通用码。

### API-14 `POST /cases/{case_no}/archive`

- **路由签名**：`def archive_case(case_no: str, body: ArchiveRequest, current_user: CurrentUser = Depends(require_roles("reviewer")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`case_no`（`str`，路径参数，必填）。
- **service 调用与参数转换**：`payload = body.model_dump()` → `case_service.archive_case(case_no, payload, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `case_no`、`status`、`archived_at`（明细见 `api-contract API-14`）。
- **错误码**：`10001`、`30001`、`30002`（状态非 `resolved` 且非归档）、`30005`（存在 `pending` 黑名单确认）、`30006`（存在未收尾恢复批次）、`30007`（已归档且非本人本轮重复）、`40001`、通用码。

---

## 4. `api/simulate.py` — 事件仿真（API-15 ~ API-16）

**路由器定义与 import 清单**

- 允许 import：`typing.Any`、`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.Query`、`pydantic.BaseModel`、`pydantic.Field`、`api.deps.CurrentUser`、`api.deps.require_roles`、`api.deps.get_request_id`、`core.response.ok`、`services.simulate_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-15 | `POST /simulate` | `run_simulation` | `Depends(require_roles("reviewer", "strategist"))` | `SimulateRunRequest` | `simulate_service.run_simulation(body.model_dump(), current_user)` | `ok(data, request_id)` |
| API-16 | `GET /simulate/samples` | `list_samples` | `Depends(require_roles("reviewer", "strategist"))` | 无（4 个 Query） | `simulate_service.list_samples(event_type, keyword, page, page_size)` | `ok(data, request_id)` |

**本文件请求模型字段表**

| 模型 | 字段 | 类型 | 必填 | 默认 | 校验约束 |
| --- | --- | --- | --- | --- | --- |
| `SimulateRunRequest` | `event_type` | `str` | 是 | 无 | 五类事件之一，service 校验 `10002` |
| `SimulateRunRequest` | `event_basic` | `dict[str, Any]` | 否 | `{}` | 可选基础字段字典 |
| `SimulateRunRequest` | `features` | `dict[str, Any]` | 是 | 无 | 必须含 14 键且类型正确（service 校验 `10001`） |
| `SimulateRunRequest` | `sample_event_no` | `str \| None` | 否 | `None` | 样本事件号 |
| `SimulateRunRequest` | `simulate_fault` | `str \| None` | 否 | `None` | 取值 `timeout/exception`，service 校验 `10002` |

### API-15 `POST /simulate`

- **路由签名**：`def run_simulation(body: SimulateRunRequest, current_user: CurrentUser = Depends(require_roles("reviewer", "strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`simulate_service.run_simulation(body.model_dump(), current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`，字段 `input, list_check, rule_hits, score, risk_level, decision, side_effect`，动作及故障演练信息位于 `decision` 对象。
- **错误码**：`10001`（缺少特征或类型错误）、`10002`（枚举非法）、`50002`（读取失败）。

### API-16 `GET /simulate/samples`

- **路由签名**：`def list_samples(event_type: str | None = Query(None), keyword: str | None = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("reviewer", "strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`event_type`（`str | None`，默认 `None`）；`keyword`（`str | None`，默认 `None`）；`page`（`int`，默认 `1`，`ge=1`）；`page_size`（`int`，默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`simulate_service.list_samples(event_type, keyword, page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-16`）。
- **错误码**：`10001`、`10002`（`event_type` 非法）、通用码。

---

## 5. `api/dashboard.py` — 态势大盘（API-17 ~ API-18）

**路由器定义与 import 清单**

- 允许 import：`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.Query`、`api.deps.CurrentUser`、`api.deps.get_current_user`、`api.deps.get_request_id`、`core.response.ok`、`services.dashboard_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-17 | `GET /dashboard/overview` | `get_overview` | `Depends(get_current_user)` | 无（1 个 Query） | `dashboard_service.get_overview(time_range, current_user)` | `ok(data, request_id)` |
| API-18 | `GET /dashboard/degrade` | `get_degrade` | `Depends(get_current_user)` | 无（6 个 Query） | `dashboard_service.get_degrade(time_range, event_no, fault_type, fallback_action, page, page_size)` | `ok(data, request_id)` |

### API-17 `GET /dashboard/overview`

- **路由签名**：`def get_overview(time_range: str = Query("today"), current_user: CurrentUser = Depends(get_current_user), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`time_range`（`str`，选填，默认 `"today"`，取值 `today/7d/30d`，由 service 校验）。
- **service 调用与参数转换**：`dashboard_service.get_overview(time_range, current_user)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `range`、`kpi`、`trend`、`event_dist`、`top_rules`（明细见 `api-contract API-17`）。
- **错误码**：`10001`、`10002`（`time_range` 非法）、通用码。

### API-18 `GET /dashboard/degrade`

- **路由签名**：`def get_degrade(time_range: str = Query("today"), event_no: str | None = Query(None, max_length=32), fault_type: str | None = Query(None), fallback_action: str | None = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(get_current_user), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`time_range`（`str`，默认 `"today"`）；`event_no`（`str | None`，默认 `None`，`max_length=32`）；`fault_type`（`str | None`，默认 `None`，`timeout/exception`）；`fallback_action`（`str | None`，默认 `None`，`fail_open/fail_closed`）；`page`（`int`，默认 `1`，`ge=1`）；`page_size`（`int`，默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`dashboard_service.get_degrade(time_range, event_no, fault_type, fallback_action, page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `range`、`degrade_pass_count`、`list`、`total`、`page`、`page_size`（明细见 `api-contract API-18` 与第 12 章上游修订）。
- **错误码**：`10001`、`10002`、通用码。

---

## 6. `api/rules.py` — 规则与阈值（API-19 ~ API-26）

**路由器定义与 import 清单**

- 允许 import：`typing.Any`、`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.Query`、`pydantic.BaseModel`、`pydantic.Field`、`api.deps.CurrentUser`、`api.deps.require_roles`、`api.deps.get_request_id`、`core.response.ok`、`services.rule_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-19 | `GET /rules` | `list_rules` | `Depends(require_roles("strategist"))` | 无（5 个 Query） | `rule_service.list_rules(filters, page, page_size)` | `ok(data, request_id)` |
| API-20 | `GET /rules/{rule_id}` | `get_rule` | `Depends(require_roles("strategist"))` | 无 | `rule_service.get_rule(rule_id)` | `ok(data, request_id)` |
| API-21 | `POST /rules` | `create_rule` | `Depends(require_roles("strategist"))` | `RuleCreateRequest` | `rule_service.create_rule(body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-22 | `PUT /rules/{rule_id}` | `update_rule` | `Depends(require_roles("strategist"))` | `RuleUpdateRequest` | `rule_service.update_rule(rule_id, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-23 | `POST /rules/{rule_id}/toggle` | `toggle_rule` | `Depends(require_roles("strategist"))` | `RuleToggleRequest` | `rule_service.toggle_rule(rule_id, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-24 | `GET /rules/{rule_id}/versions` | `list_rule_versions` | `Depends(require_roles("strategist"))` | 无（2 个 Query） | `rule_service.list_rule_versions(rule_id, page, page_size)` | `ok(data, request_id)` |
| API-25 | `GET /thresholds` | `get_thresholds` | `Depends(require_roles("strategist"))` | 无 | `rule_service.get_thresholds()` | `ok(data, request_id)` |
| API-26 | `PUT /thresholds` | `update_thresholds` | `Depends(require_roles("strategist"))` | `ThresholdUpdateRequest` | `rule_service.update_thresholds(body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |

**本文件请求模型字段表**

| 模型 | 字段 | 类型 | 必填 | 默认 | 校验约束 |
| --- | --- | --- | --- | --- | --- |
| `RuleCreateRequest` | `rule_code` | `str` | 是 | 无 | `min_length=2, max_length=32`（大写字母/数字/连字符，service 复核） |
| `RuleCreateRequest` | `rule_name` | `str` | 是 | 无 | `min_length=2, max_length=40` |
| `RuleCreateRequest` | `event_type` | `str` | 是 | 无 | `all` 或五类之一，service 校验 `10002` |
| `RuleCreateRequest` | `conditions` | `dict[str, Any]` | 是 | 无 | AST 结构由 service 校验 `10003` |
| `RuleCreateRequest` | `score` | `int` | 是 | 无 | `ge=1, le=100` |
| `RuleCreateRequest` | `change_reason` | `str` | 是 | 无 | `min_length=5, max_length=200` |
| `RuleCreateRequest` | `verify_method` | `str` | 是 | 无 | `simulation/replay/experience`，service 校验 `10002` |
| `RuleUpdateRequest` | `version` | `int` | 是 | 无 | `ge=1` |
| `RuleUpdateRequest` | `rule_name` | `str` | 是 | 无 | `min_length=2, max_length=40` |
| `RuleUpdateRequest` | `event_type` | `str` | 是 | 无 | `all` 或五类之一，service 校验 `10002` |
| `RuleUpdateRequest` | `conditions` | `dict[str, Any]` | 是 | 无 | AST 结构由 service 校验 `10003` |
| `RuleUpdateRequest` | `score` | `int` | 是 | 无 | `ge=1, le=100` |
| `RuleUpdateRequest` | `change_reason` | `str` | 是 | 无 | `min_length=5, max_length=200` |
| `RuleUpdateRequest` | `verify_method` | `str` | 是 | 无 | `simulation/replay/experience`，service 校验 `10002` |
| `RuleToggleRequest` | `enabled` | `Any` | 是 | 无 | **不使用 Pydantic `bool`**；须为 Python `bool`，非法 → `10002` |
| `RuleToggleRequest` | `change_reason` | `str` | 是 | 无 | `min_length=5, max_length=200` |
| `RuleToggleRequest` | `verify_method` | `str` | 是 | 无 | `simulation/replay/experience`，service 校验 `10002` |
| `ThresholdUpdateRequest` | `version` | `int` | 是 | 无 | `ge=1` |
| `ThresholdUpdateRequest` | `review_threshold` | `int` | 是 | 无 | `ge=1, le=98` |
| `ThresholdUpdateRequest` | `reject_threshold` | `int` | 是 | 无 | `ge=2, le=99`（`0 < review < reject < 100` 由 service 校验 `10003`） |
| `ThresholdUpdateRequest` | `change_reason` | `str` | 是 | 无 | `min_length=5, max_length=200` |
| `ThresholdUpdateRequest` | `verify_method` | `str` | 是 | 无 | `simulation/replay/experience`，service 校验 `10002` |

### API-19 `GET /rules`

- **路由签名**：`def list_rules(keyword: str | None = Query(None), event_type: str | None = Query(None), enabled: int | None = Query(None, ge=0, le=1), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`keyword`（`str | None`）；`event_type`（`str | None`）；`enabled`（`int | None`，`ge=0, le=1`）；`page`（默认 `1`，`ge=1`）；`page_size`（默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`filters = {"keyword": keyword, "event_type": event_type, "enabled": None if enabled is None else bool(enabled)}` → `rule_service.list_rules(filters, page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-19`）。
- **错误码**：`10001`、`10002`、通用码（`30201` 非策略师）。

### API-20 `GET /rules/{rule_id}`

- **路由签名**：`def get_rule(rule_id: int, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`rule_id`（`int`，路径参数，必填）。
- **service 调用与参数转换**：`rule_service.get_rule(rule_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `rule_id`、`rule_code`、`rule_name`、`event_type`、`conditions`、`score`、`enabled`、`version`、`updated_at`（明细见 `api-contract API-20`）。
- **错误码**：`30301`（规则不存在）、通用码。

### API-21 `POST /rules`

- **路由签名**：`def create_rule(body: RuleCreateRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`rule_service.create_rule(body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `rule_id`、`rule_code`、`version`、`enabled`（明细见 `api-contract API-21`）。
- **错误码**：`10001`、`10002`、`10003`（AST / 分值非法）、`20006`（规则编码已存在）、通用码。

### API-22 `PUT /rules/{rule_id}`

- **路由签名**：`def update_rule(rule_id: int, body: RuleUpdateRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`rule_id`（`int`，路径参数，必填）。
- **service 调用与参数转换**：`rule_service.update_rule(rule_id, body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `rule_id`、`version`、`updated_at`（明细见 `api-contract API-22`）。
- **错误码**：`10001`、`10002`、`10003`、`30301`、`40006`（版本冲突，`data.latest_version` / `data.your_version`）、通用码。

### API-23 `POST /rules/{rule_id}/toggle`

- **路由签名**：`def toggle_rule(rule_id: int, body: RuleToggleRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`rule_id`（`int`，路径参数，必填）。
- **service 调用与参数转换**：`rule_service.toggle_rule(rule_id, body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `rule_id`、`enabled`、`version`（明细见 `api-contract API-23`）。
- **错误码**：`10001`（缺原因 / 验证方式）、`10002`（`enabled` 非布尔）、`30301`、通用码。

### API-24 `GET /rules/{rule_id}/versions`

- **路由签名**：`def list_rule_versions(rule_id: int, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`rule_id`（`int`，路径参数，必填）；`page`（默认 `1`，`ge=1`）；`page_size`（默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`rule_service.list_rule_versions(rule_id, page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-24`）。
- **错误码**：`30301`、通用码。

### API-25 `GET /thresholds`

- **路由签名**：`def get_thresholds(current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`rule_service.get_thresholds()`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `version`、`review_threshold`、`reject_threshold`、`updated_at`（明细见 `api-contract API-25`）。
- **错误码**：通用码。

### API-26 `PUT /thresholds`

- **路由签名**：`def update_thresholds(body: ThresholdUpdateRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`rule_service.update_thresholds(body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `version`、`review_threshold`、`reject_threshold`、`updated_at`（明细见 `api-contract API-26`）。
- **错误码**：`10001`、`10002`、`10003`（阈值不满足 `0 < 人审 < 拦截 < 100`）、`40006`（版本冲突，`data.latest_version` / `data.your_version`）、通用码。

---

## 7. `api/lists.py` — 黑白灰名单（API-27 ~ API-32）

**路由器定义与 import 清单**

- 允许 import：`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.File`、`fastapi.Query`、`fastapi.Response`、`fastapi.UploadFile`、`pydantic.BaseModel`、`pydantic.Field`、`api.deps.CurrentUser`、`api.deps.require_roles`、`api.deps.get_request_id`、`core.response.ok`、`services.list_service`。
- 模块级声明：`router = APIRouter()`。
- **路由注册顺序要求**：API-31（`POST /lists/import`）与 API-32（`GET /lists/import-template`）必须写在 API-29（`PUT /lists/{entry_id}`）与 API-30（`POST /lists/{entry_id}/remove`）之前，确保静态路径优先匹配。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-27 | `GET /lists` | `list_entries` | `Depends(require_roles("strategist"))` | 无（6 个 Query） | `list_service.list_entries(filters, page, page_size)` | `ok(data, request_id)` |
| API-28 | `POST /lists` | `create_entry` | `Depends(require_roles("strategist"))` | `ListCreateRequest` | `list_service.create_entry(body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-31 | `POST /lists/import` | `import_entries` | `Depends(require_roles("strategist"))` | `UploadFile`（multipart `file`） | `list_service.import_entries(data, filename, current_user, request_id)` | `ok(data, request_id)` |
| API-32 | `GET /lists/import-template` | `download_template` | `Depends(require_roles("strategist"))` | 无 | `list_service.download_template()` | `Response` CSV 文件流 |
| API-29 | `PUT /lists/{entry_id}` | `update_entry` | `Depends(require_roles("strategist"))` | `ListUpdateRequest` | `list_service.update_entry(entry_id, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |
| API-30 | `POST /lists/{entry_id}/remove` | `remove_entry` | `Depends(require_roles("strategist"))` | `ListRemoveRequest` | `list_service.remove_entry(entry_id, body.model_dump(), current_user, request_id)` | `ok(data, request_id)` |

**本文件请求模型字段表**

| 模型 | 字段 | 类型 | 必填 | 默认 | 校验约束 |
| --- | --- | --- | --- | --- | --- |
| `ListCreateRequest` | `list_type` | `str` | 是 | 无 | `black/white/grey`，service 校验 `10002` |
| `ListCreateRequest` | `dimension` | `str` | 是 | 无 | `user/phone/ip/device/address`，service 校验 `10002` |
| `ListCreateRequest` | `value` | `str` | 是 | 无 | `min_length=1, max_length=255` |
| `ListCreateRequest` | `reason` | `str` | 是 | 无 | `min_length=2, max_length=200` |
| `ListCreateRequest` | `expire_at` | `str \| None` | 否 | `None` | 北京时间字符串，service 校验格式 |
| `ListUpdateRequest` | `reason` | `str` | 是 | 无 | `min_length=2, max_length=200` |
| `ListUpdateRequest` | `expire_at` | `str \| None` | 否 | `None` | 北京时间字符串，service 校验格式 |
| `ListRemoveRequest` | `remove_reason` | `str` | 是 | 无 | `min_length=2, max_length=200` |

另有非 Pydantic 请求体：API-31 接收 `file: UploadFile = File(...)`（multipart 字段名 `file`，同步调用 `file.file.read()` 取 `bytes`，超过 2 MB 由 service 判 `10001`，`filename = file.filename or ""`）。

### API-27 `GET /lists`

- **路由签名**：`def list_entries(list_type: str | None = Query(None), dimension: str | None = Query(None), effective_status: str | None = Query(None), keyword: str | None = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`list_type` / `dimension` / `effective_status` / `keyword`（均 `str | None`，默认 `None`）；`page`（默认 `1`，`ge=1`）；`page_size`（默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`filters = {"list_type": list_type, "dimension": dimension, "effective_status": effective_status, "keyword": keyword}` → `list_service.list_entries(filters, page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-27`）。
- **错误码**：`10001`、`10002`、通用码。

### API-28 `POST /lists`

- **路由签名**：`def create_entry(body: ListCreateRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`list_service.create_entry(body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `entry_id`、`list_type`、`dimension`、`value`、`status`、`expire_at`（明细见 `api-contract API-28`）。
- **错误码**：`10001`（值格式 / 原因长度非法）、`10002`、`20004`（同键已生效）、通用码。

### API-29 `PUT /lists/{entry_id}`

- **路由签名**：`def update_entry(entry_id: int, body: ListUpdateRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`entry_id`（`int`，路径参数，必填）。
- **service 调用与参数转换**：`list_service.update_entry(entry_id, body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `entry_id`、`reason`、`expire_at`、`updated_at`（明细见 `api-contract API-29`）。
- **错误码**：`10001`、`30009`（当前为 `expired` / `removed`，不可编辑）、`30301`（名单不存在）、通用码。

### API-30 `POST /lists/{entry_id}/remove`

- **路由签名**：`def remove_entry(entry_id: int, body: ListRemoveRequest, current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`entry_id`（`int`，路径参数，必填）。
- **service 调用与参数转换**：`list_service.remove_entry(entry_id, body.model_dump(), current_user, request_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `entry_id`、`status`、`removed_at`（明细见 `api-contract API-30`）。
- **错误码**：`10001`、`30009`（非生效中状态不可移出）、`30301`、通用码。

### API-31 `POST /lists/import`

- **路由签名**：`def import_entries(file: UploadFile = File(...), current_user: CurrentUser = Depends(require_roles("strategist")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无（multipart 表单字段 `file`）。
- **service 调用与参数转换**：`data = file.file.read()`，`filename = file.filename or ""` → `list_service.import_entries(data, filename, current_user, request_id)`。
- **返回 `data` 组装**：`return ok(res, request_id)`；顶层键为 `imported_count`、`entry_ids`（明细见 `api-contract API-31`）。
- **错误码**：`10001`（文件缺失 / 类型 / 大小 / 列数非法）、`20005`（任一行校验失败或同键已生效，`data.errors` 列出全部错误行号与原因）、通用码。

### API-32 `GET /lists/import-template`

- **路由签名**：`def download_template(current_user: CurrentUser = Depends(require_roles("strategist"))) -> Response`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`csv_bytes = list_service.download_template()`。
- **返回组装**：**不套 `ok()`**，直接 `return Response(content=csv_bytes, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=list-import-template.csv"})`。
- **错误码**：失败时仍返回统一 JSON 信封：`30101` ~ `30301`、通用码。

---

## 8. `api/audit.py` — 审计日志中心（API-33 ~ API-35）

**路由器定义与 import 清单**

- 允许 import：`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.Query`、`api.deps.CurrentUser`、`api.deps.require_roles`、`api.deps.get_request_id`、`core.response.ok`、`services.audit_service`。
- 模块级声明：`router = APIRouter()`。
- **路由注册顺序要求**：API-35（`GET /audit-logs/verify`）**必须写在** API-34（`GET /audit-logs/{audit_id}`）**之前**，防止 `"verify"` 被动态参数 `{audit_id: int}` 捕获触发 `10001`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-33 | `GET /audit-logs` | `list_audit_logs` | `Depends(require_roles("admin"))` | 无（7 个 Query） | `audit_service.list_audit_logs(filters, page, page_size)` | `ok(data, request_id)` |
| API-35 | `GET /audit-logs/verify` | `verify_chain` | `Depends(require_roles("admin"))` | 无 | `audit_service.verify_chain()` | `ok(data, request_id)` |
| API-34 | `GET /audit-logs/{audit_id}` | `get_audit_log` | `Depends(require_roles("admin"))` | 无 | `audit_service.get_audit_log(audit_id)` | `ok(data, request_id)` |

### API-33 `GET /audit-logs`

- **路由签名**：`def list_audit_logs(action_type: str | None = Query(None), operator: str | None = Query(None), object_id: str | None = Query(None), start_time: str | None = Query(None), end_time: str | None = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("admin")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`action_type` / `operator` / `object_id` / `start_time` / `end_time`（均 `str | None`，默认 `None`）；`page`（默认 `1`，`ge=1`）；`page_size`（默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`filters = {"action_type": action_type, "operator": operator, "object_id": object_id, "start_time": start_time, "end_time": end_time}` → `audit_service.list_audit_logs(filters, page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-33`）。
- **错误码**：`10001`（时间范围 / 分页非法）、`10002`（`action_type` 非法）、通用码（`30201` 非管理员）。

### API-34 `GET /audit-logs/{audit_id}`

- **路由签名**：`def get_audit_log(audit_id: int, current_user: CurrentUser = Depends(require_roles("admin")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`audit_id`（`int`，路径参数，必填；非数字路径由 FastAPI 校验转 `10001`）。
- **service 调用与参数转换**：`audit_service.get_audit_log(audit_id)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `audit_id`、`action_type`、`object_type`、`object_id`、`operator`、`before_snapshot`、`after_snapshot`、`prev_hash`、`entry_hash`、`created_at`（明细见 `api-contract API-34`）。
- **错误码**：`30301`（审计记录不存在）、通用码。

### API-35 `GET /audit-logs/verify`

- **路由签名**：`def verify_chain(current_user: CurrentUser = Depends(require_roles("admin")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`audit_service.verify_chain()`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `valid`、`checked_count`、`broken_audit_id`、`reason`（明细见 `api-contract API-35`）。
- **错误码**：通用码。

---

## 9. `api/system.py` — 系统与账号配置（API-36 ~ API-37）

**路由器定义与 import 清单**

- 允许 import：`fastapi.APIRouter`、`fastapi.Depends`、`fastapi.Query`、`api.deps.CurrentUser`、`api.deps.require_roles`、`api.deps.get_request_id`、`core.response.ok`、`services.system_service`。
- 模块级声明：`router = APIRouter()`。

**本文件路由函数清单表**

| API 编号 | Method & Path | 路由函数名 | 角色依赖 | 请求模型 | 调用 service 函数 | 返回 |
| --- | --- | --- | --- | --- | --- | --- |
| API-36 | `GET /system/accounts` | `list_accounts` | `Depends(require_roles("admin"))` | 无（2 个 Query） | `system_service.list_accounts(page, page_size)` | `ok(data, request_id)` |
| API-37 | `GET /system/params` | `get_system_params` | `Depends(require_roles("admin"))` | 无 | `system_service.get_system_params()` | `ok(data, request_id)` |

### API-36 `GET /system/accounts`

- **路由签名**：`def list_accounts(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), current_user: CurrentUser = Depends(require_roles("admin")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：`page`（`int`，默认 `1`，`ge=1`）；`page_size`（`int`，默认 `20`，`ge=1, le=100`）。
- **service 调用与参数转换**：`system_service.list_accounts(page, page_size)`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `list`、`total`、`page`、`page_size`（明细见 `api-contract API-36` 与第 12 章上游修订）。
- **错误码**：通用码（`30201` 非管理员）。

### API-37 `GET /system/params`

- **路由签名**：`def get_system_params(current_user: CurrentUser = Depends(require_roles("admin")), request_id: str = Depends(get_request_id)) -> dict`
- **路径 / 查询参数**：无。
- **service 调用与参数转换**：`system_service.get_system_params()`。
- **返回 `data` 组装**：`return ok(data, request_id)`；顶层键为 `response_time_budget_ms`、`feature_windows`、`merge_window_minutes`、`grey_default_days`、`graph_node_limit`、`audit_retention_days`、`fallback_policy`（明细见 `api-contract API-37` 与第 12 章上游修订）。
- **错误码**：通用码。

---

## 10. 路由层 Pydantic 请求模型汇总

统一约束：枚举类字段一律使用 `str`（由 service 校验并返回 `10002`）；长度类使用 `min_length` / `max_length`；数值类使用 `ge` / `le`；`round_no: int = Field(..., ge=1)`；可选字段默认 `None`。

| 模型 | 字段 | 类型 | 必填 | 默认 | 校验约束（等价 `Field(...)` 声明） |
| --- | --- | --- | --- | --- | --- |
| `LoginRequest` | `username` | `str` | 是 | 无 | `Field(..., min_length=1, max_length=64)` |
| `LoginRequest` | `password` | `str` | 是 | 无 | `Field(..., min_length=1, max_length=128)` |
| `ClaimRequest` | `round_no` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `ReleaseRequest` | `round_no` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `ReleaseRequest` | `release_reason` | `str \| None` | 否 | `None` | `Field(None, max_length=200)` |
| `BlacklistTarget` | `dimension` | `str` | 是 | 无 | `Field(...)`；service 校验 `user/phone/ip/device/address` → `10002` |
| `BlacklistTarget` | `value` | `str` | 是 | 无 | `Field(..., min_length=1, max_length=255)` |
| `DisposeRequest` | `round_no` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `DisposeRequest` | `conclusion` | `str` | 是 | 无 | `Field(...)`；service 校验 `manual_pass/manual_reject/manual_reject_blacklist` → `10002` |
| `DisposeRequest` | `reason` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=200)` |
| `DisposeRequest` | `blacklist_targets` | `list[BlacklistTarget]` | 否 | `[]` | `Field(default_factory=list)`；仅 `manual_reject_blacklist` 时 service 要求非空且 ≤ 20 项 |
| `ReopenRequest` | `round_no` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `ReopenRequest` | `reason` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=255)` |
| `ReverseRequest` | `round_no` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `ReverseRequest` | `conclusion` | `str` | 是 | 无 | `Field(...)`；service 校验 `manual_pass/manual_reject` → `10002` |
| `ReverseRequest` | `reason` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=200)` |
| `BlacklistConfirmItem` | `list_entry_id` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `BlacklistConfirmItem` | `decision` | `str` | 是 | 无 | `Field(...)`；service 校验 `keep/remove` → `10002` |
| `BlacklistConfirmRequest` | `confirm_batch_id` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `BlacklistConfirmRequest` | `items` | `list[BlacklistConfirmItem]` | 是 | 无 | `Field(...)` |
| `ArchiveRequest` | `round_no` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `ArchiveRequest` | `reason` | `str \| None` | 否 | `None` | `Field(None, max_length=255)` |
| `SimulateRunRequest` | `event_type` | `str` | 是 | 无 | `Field(...)`；service 校验五类事件 → `10002` |
| `SimulateRunRequest` | `event_basic` | `dict[str, Any]` | 否 | `{}` | `Field(default_factory=dict)` |
| `SimulateRunRequest` | `features` | `dict[str, Any]` | 是 | 无 | `Field(...)`；14 键与类型由 service 校验 → `10001` |
| `SimulateRunRequest` | `sample_event_no` | `str \| None` | 否 | `None` | `Field(None)` |
| `SimulateRunRequest` | `simulate_fault` | `str \| None` | 否 | `None` | `Field(None)`；service 校验 `timeout/exception` → `10002` |
| `RuleCreateRequest` | `rule_code` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=32)` |
| `RuleCreateRequest` | `rule_name` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=40)` |
| `RuleCreateRequest` | `event_type` | `str` | 是 | 无 | `Field(...)`；`all` 或五类之一 |
| `RuleCreateRequest` | `conditions` | `dict[str, Any]` | 是 | 无 | `Field(...)`；AST 由 service 校验 → `10003` |
| `RuleCreateRequest` | `score` | `int` | 是 | 无 | `Field(..., ge=1, le=100)` |
| `RuleCreateRequest` | `change_reason` | `str` | 是 | 无 | `Field(..., min_length=5, max_length=200)` |
| `RuleCreateRequest` | `verify_method` | `str` | 是 | 无 | `Field(...)`；`simulation/replay/experience` |
| `RuleUpdateRequest` | `version` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `RuleUpdateRequest` | `rule_name` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=40)` |
| `RuleUpdateRequest` | `event_type` | `str` | 是 | 无 | `Field(...)`；`all` 或五类之一 |
| `RuleUpdateRequest` | `conditions` | `dict[str, Any]` | 是 | 无 | `Field(...)`；AST 由 service 校验 → `10003` |
| `RuleUpdateRequest` | `score` | `int` | 是 | 无 | `Field(..., ge=1, le=100)` |
| `RuleUpdateRequest` | `change_reason` | `str` | 是 | 无 | `Field(..., min_length=5, max_length=200)` |
| `RuleUpdateRequest` | `verify_method` | `str` | 是 | 无 | `Field(...)`；`simulation/replay/experience` |
| `RuleToggleRequest` | `enabled` | `Any` | 是 | 无 | `Field(...)`；service 校验 Python `bool` → `10002` |
| `RuleToggleRequest` | `change_reason` | `str` | 是 | 无 | `Field(..., min_length=5, max_length=200)` |
| `RuleToggleRequest` | `verify_method` | `str` | 是 | 无 | `Field(...)`；`simulation/replay/experience` |
| `ThresholdUpdateRequest` | `version` | `int` | 是 | 无 | `Field(..., ge=1)` |
| `ThresholdUpdateRequest` | `review_threshold` | `int` | 是 | 无 | `Field(..., ge=1, le=98)` |
| `ThresholdUpdateRequest` | `reject_threshold` | `int` | 是 | 无 | `Field(..., ge=2, le=99)`；`0 < review < reject < 100` 由 service 校验 → `10003` |
| `ThresholdUpdateRequest` | `change_reason` | `str` | 是 | 无 | `Field(..., min_length=5, max_length=200)` |
| `ThresholdUpdateRequest` | `verify_method` | `str` | 是 | 无 | `Field(...)`；`simulation/replay/experience` |
| `ListCreateRequest` | `list_type` | `str` | 是 | 无 | `Field(...)`；`black/white/grey` |
| `ListCreateRequest` | `dimension` | `str` | 是 | 无 | `Field(...)`；`user/phone/ip/device/address` |
| `ListCreateRequest` | `value` | `str` | 是 | 无 | `Field(..., min_length=1, max_length=255)` |
| `ListCreateRequest` | `reason` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=200)` |
| `ListCreateRequest` | `expire_at` | `str \| None` | 否 | `None` | `Field(None)` |
| `ListUpdateRequest` | `reason` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=200)` |
| `ListUpdateRequest` | `expire_at` | `str \| None` | 否 | `None` | `Field(None)` |
| `ListRemoveRequest` | `remove_reason` | `str` | 是 | 无 | `Field(..., min_length=2, max_length=200)` |

---

## 11. 自检表与偏差 / 缺口记录

| 序号 | 自检项 | 状态 |
| --- | --- | --- |
| 1 | 37 个接口编号、Method、Path、角色与 `api-contract §1.4` 逐行一致 | ☑ |
| 2 | 每个接口均含完整规格（签名 / 参数表 / service 调用与转换 / 返回 data 组装 / 错误码，含路由器与 7 列清单表） | ☑ |
| 3 | 全部路由函数为普通 `def`，无 `async def` | ☑ |
| 4 | `api/*` 不 import `repositories/*` 或 `core.database` | ☑ |
| 5 | 除 API-32 外全部 `return ok(..., request_id)` | ☑ |
| 6 | 枚举字段未在 Pydantic 使用 `Literal`（由 service 校验并返回 `10002`） | ☑ |
| 7 | 每个接口的错误码是本接口专属清单、且全部在 `api-contract §2` 的 33 个码内 | ☑ |
| 8 | `api/audit.py` 中 API-35 写在 API-34 之前（且 `api/lists.py` 中 API-31/32 写在 `/lists/{entry_id}` 之前，均有说明） | ☑ |
| 9 | 第 12 章 5 项上游同步修订齐全 | ☑ |
| 10 | 全部请求模型字段表含「字段 / 类型 / 必填 / 默认 / 校验约束」 | ☑ |

**偏差 / 缺口记录**：无。

---

## 12. 上游同步修订（detail-01 / detail-02）

API-18、36、37 的五项定义已回填。账号分页与降级查询 SQL 见 detail-01 的 `user_repo.list_users` 和 `event_repo.list_degrade_events`。服务签名与返回值见 detail-02 的 `dashboard_service.get_degrade`、`system_service.list_accounts` 和 `system_service.get_system_params`。本章仅作索引。