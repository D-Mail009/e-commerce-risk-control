# 电商风险控制系统 — 模块设计文档（`docs/module-design.md`）

**文档版本**：V1.2（校验修订）
**对应 DDL**：`sql/schema.sql`（20 张表，MySQL 8.0+ / InnoDB / `utf8mb4_0900_ai_ci`）
**对应接口契约**：`docs/api-contract.md`（`API-01` ~ `API-37`）
**对齐依据**：`architecture.md` 总纲（§6 / §7 / §8）、PRD V1.6、`ui.md`（§2.2 / §4.1–§4.7 / §6）与全部定稿决策

---

## 1. 文档目标与边界

本文档是电商风险控制系统模块设计阶段的唯一设计说明，约束后端服务、初始化脚本、造数脚本与前端联调在数据语义、状态流转、并发锁序、幂等边界和审计口径上保持完全一致。

本期严格遵守以下工程边界：

1. **物理库表锁定 20 张**：不新增历史表、幂等表、登录限制表、支付单表或独立黑名单确认批次表。
2. **无物理外键与高级库特性**：不使用外键、存储过程、触发器、视图、分区表、`FULLTEXT`、生成列、函数索引、不可见索引及 `CHECK` 约束；全部完整性与业务规则由应用层显式事务与唯一索引保障。
3. **不引入外部消息队列与定时任务**：特征聚合直查业务表，`list_entry` 过期态（`expired`）由读时派生，恢复中断通过重复调用同一 `reverse` 接口续办。

---

## 2. 全局统一约定

### 2.1 时间与时区

- 数据库所有时间列统一为 `DATETIME(3)`，存储 **UTC** 时间，连接会话固定 `SET time_zone = '+00:00'`。
- 接口层输入输出统一使用北京时间（`UTC+8`）字符串，格式 `YYYY-MM-DD HH:mm:ss`；后端在入库前减 8 小时转 UTC，返回前加 8 小时转北京时间。
- 统计窗口（1 小时、24 小时、7 天、30 天）统一以业务事件时间 `risk_event.event_time` 为基准计算。

### 2.2 金额、编号与大小写规范

- 金额统一使用 `DECIMAL(12,2)`，接口层统一以保留两位小数的字符串传输与序列化（如 `"199.00"`）。
- `buyers.buyer_no` 与 `devices.device_no` 仅允许**大写字母、数字、连字符**（正则 `^[A-Z0-9-]+$`），防止 `utf8mb4_0900_ai_ci` 排序规则下大小写不敏感导致主体误合并。
- `risk_event.event_no` 由调用方（造数脚本）生成，全局唯一，长度 `<= 32` 字符（如 `EVT20261221000101`）。
- 事件编号按原始非空文本区分大小写。判定响应含发生时间、类型、单号、首次建案标志，字段以 API-04 为准。

### 2.3 主键与业务编号并列返回规则

- **库内**：所有主键与关联列一律使用 `BIGINT UNSIGNED`（`buyers.id`、`devices.id`、`risk_case.id` 等）。
- **字段命名备注**：`schema.sql` 中买家注册 IP 列名为 **`buyers.reg_ip`**（总纲 §6.2 写作 `buyers.ip`），后续特征 SQL（如 `same_ip_reg_users_24h`）统一使用 **`buyers.reg_ip`**。
- **接口请求体**：`POST /api/events/ingest` 沿用上游业务语义，`user_id` 传 `buyer_no` 字符串，`device_id` 传 `device_no` 字符串。
- **接口响应体**：查询与详情响应统一「数值主键 + 字符串编号」并列返回（`buyer_id` + `buyer_no`、`device_id` + `device_no`、`case_id` + `case_no`、`event_id` + `event_no`、`order_id` + `order_no`）。

### 2.4 `user_id` 二义性隔离声明

| 所属域 | 涉及字段 | 实际关联 | 含义 |
| --- | --- | --- | --- |
| **买家域** | `risk_event.user_id` | `buyers.id` | 涉事电商买家主键 |
| **内部人员域** | `rule_version.user_id`、`case_actions.user_id`、`audit_log.user_id` 及认领/重开/归档/创建/更新人字段 | `users.id` | 风控后台内部操作账号主键 |

> **铁律**：接口响应中内部操作人字段仍用 `user_id`（数值 `users.id`）+ `username`，**严禁**把买家编号放入响应字段 `user_id`。两域物理隔离，禁止跨表以同值推断为同一主体。

### 2.5 统一接口约定（HTTP / 信封 / 鉴权 / 分页 / 排序）

- **统一响应信封**：`{ "code": 0, "message": "ok", "data": {}, "request_id": "req_..." }`。
- **HTTP 状态码与 `code` 规则**：
  - 业务成功（含幂等重放 `idempotent_replay: true`）：HTTP `200` + `code: 0`；
  - 参数校验/业务拒绝/状态流转/并发冲突（`1xxxx` ~ `4xxxx`）：HTTP `200` + 对应 `code`；
  - 认证失败（未登录、令牌缺失、令牌失效或过期、账号停用、用户名或密码错误）：HTTP `401` + `30101` ~ `30104`；
  - 无权限（角色不匹配）：HTTP `403` + `30201`；
  - 资源不存在（业务对象或路由）：HTTP `404` + `30301`；
  - 未捕获异常/数据库不可用/兜底写入失败：HTTP `500` + `5xxxx` 对应码。
- **`request_id` 生成与回传**：若请求头携带 `X-Request-Id` 且合法则沿用，否则由后端中间件生成（格式 `req_YYYYMMDDHHmmss_<6位随机>`），写入响应头 `X-Request-Id` 与响应体 `request_id`，并透传至 `audit_log.request_id`。
- **`Authorization` 头**：除 `POST /api/auth/login` 外，所有接口（含 `POST /api/events/ingest`）均须携带 `Authorization: Bearer <token>`；造数脚本使用 `admin_a` 登录获取令牌，不向前端页面暴露 `ingest` 入口。
- **分页参数与响应**：列表接口统一接收 query 参数 `page`（从 1 开始，默认 `1`）与 `page_size`（默认 `20`，上限 `100`）；响应 `data` 固定为 `{ "list": [...], "total": 0, "page": 1, "page_size": 20 }`。
- **列表默认排序**：案件工作台按 `created_at DESC, id DESC`；规则列表按 `enabled DESC, score DESC, id ASC`；名单库按 `created_at DESC, id DESC`；规则版本时间线按 `version DESC`；审计日志按 `created_at DESC, id DESC`。

### 2.6 事件接入规范化请求摘要（`request_hash`）规则

`risk_event.request_hash` 为 `CHAR(64) NOT NULL`，写入与幂等比对共用同一套规范化规则：

1. **参与字段**：`event_type`、`user_id`、`event_time`、`device_id`、`ip`、`phone`、`address`、各业务单号（`order_no` / `coupon_record_no` / `after_sale_no`）、金额/面额（`amount` / `face_value` / `refund_amount`）。**`simulate_fault` 不参与摘要计算**。
2. **格式归一化**：时间统一为北京时间 `YYYY-MM-DD HH:mm:ss`；金额统一为两位小数字符串；空值统一为 `null`。
3. **序列化与摘要**：按字段名 ASCII 升序、UTF-8 编码、无多余空白序列化为 JSON 字符串，再计算 SHA-256 小写十六进制摘要（64 字符）。

---

## 3. 代码结构（到文件级）

### 3.1 顶层目录说明

| 目录 | 职责说明 |
| --- | --- |
| `sql/` | 唯一 DDL `schema.sql`、静态配置与情报 `seed.sql`（42 行）、库表初始化与 bcrypt 替换脚本 `init_db.py` |
| `backend/` | FastAPI 后端服务（工作目录 `backend/`，启动命令 `uvicorn main:app`） |
| `frontend/` | Vue 3（Composition API + `<script setup>`）+ Vite + **JavaScript（不用 TypeScript）** 前端工程（对齐 `ui.md` 菜单、角色路由与组件体系） |
| `scripts/` | 造数与实验脚本：`simulate_events.py`（先准备 `devices`/`buyers`，再经 `POST /api/events/ingest` 写入全部历史与实时事件）、`eval_metrics.py`（读固定特征快照 JSON，进程内直调 `evaluate` 输出效果指标，不写库） |
| `docs/` | 设计与契约文档（`module-design.md`、`api-contract.md`） |

### 3.2 后端代码结构（`backend/`）

工作目录：`backend/`，启动命令：`uvicorn main:app --host 127.0.0.1 --port 8000`

```text
backend/
├── main.py                       # FastAPI 应用入口，定义 app 实例、全局异常处理、request_id 中间件与路由注册
├── core/
│   ├── config.py                 # 读取环境变量与运行配置（DB DSN、JWT 密钥、超时阈值）
│   ├── database.py               # DBUtils.PooledDB 管理 PyMySQL 连接池（同步驱动）与 UTC 会话初始化；显式 with transaction() 短事务上下文（数据库读写路由一律普通 def，交 FastAPI 线程池）
│   ├── security.py               # bcrypt 密码校验、JWT 签发解析与 token_version 校验
│   ├── exceptions.py             # 统一业务异常类与全局错误码常量（1xxxx~5xxxx）
│   └── response.py               # 统一响应信封构造器与分页响应序列化工具
├── domain/
│   ├── evaluator.py              # 纯求值核心 evaluate(features, rules, list_hits, thresholds)（无 DB/HTTP/时钟依赖）
│   ├── ast_validator.py          # 规则两层 JSON AST 合法性校验（1~2 组、每组 1~5 条、合计 <=10）
│   ├── enums.py                  # 全局枚举定义（角色、事件、决策、案件四态、名单三态、审计 9 类等）
│   └── hash_util.py              # request_hash 规范化摘要与 audit_log 哈希链摘要计算纯函数
├── repositories/
│   ├── user_repo.py              # users 表读写与 token_version 递增
│   ├── subject_repo.py           # devices / buyers / login_history / ip_geo_dict 查询与补建
│   ├── biz_doc_repo.py           # orders / coupon_records / after_sales 状态读写与 pre_risk_status 管理
│   ├── rule_repo.py              # risk_rule / rule_version / threshold_config 读写与乐观锁更新
│   ├── list_repo.py              # list_entry 查询、派生 effective_status 筛选与行锁重激活
│   ├── event_repo.py             # risk_event / event_hits 写入、特征聚合 SQL（buyers.reg_ip）与证据回填
│   ├── case_repo.py              # risk_case / case_actions / recovery_batches / recovery_items 锁与流转读写
│   └── audit_repo.py             # audit_head 行锁串行分配与 audit_log 追加写/验链查询
├── services/
│   ├── auth_service.py           # 登录、登出与当前登录态查询
│   ├── ingest_service.py         # T1/T2/T3 事件接入编排、幂等分流、特征装配、建案与兜底回填
│   ├── simulate_service.py       # 事件仿真（复用 domain/evaluator.py，只读试算不写库）与样本提供
│   ├── case_service.py           # 工作台列表/详情聚合、认领/释放、处置/重开/改判/黑名单确认/归档与恢复续办
│   ├── rule_service.py           # 规则 CRUD、启停、版本快照与阈值配置变更（记录 pending_case_baseline）
│   ├── list_service.py           # 名单单条新增/编辑/移出、批量导入原子校验与模板导出
│   ├── dashboard_service.py      # 态势大盘统计聚合、规则命中 TOP 10 与降级监控查询
│   ├── audit_service.py          # 9 类审计写入封装、审计查询与全局哈希链校验
│   └── system_service.py         # 系统账号只读列表与运行参数查询
└── api/
    ├── deps.py                   # FastAPI 依赖注入：Bearer 令牌鉴权、角色校验（RBAC）
    ├── auth.py                   # 认证路由（API-01 ~ API-03）
    ├── ingest.py                 # 事件接入路由（API-04）
    ├── cases.py                  # 审核工作台与案件处置路由（API-05 ~ API-14）
    ├── simulate.py               # 事件仿真路由（API-15 ~ API-16）
    ├── dashboard.py              # 态势大盘路由（API-17 ~ API-18）
    ├── rules.py                  # 规则与阈值配置路由（API-19 ~ API-26）
    ├── lists.py                  # 黑白灰名单路由（API-27 ~ API-32）
    ├── audit.py                  # 审计日志中心路由（API-33 ~ API-35）
    └── system.py                 # 系统与账号配置路由（API-36 ~ API-37）
```

**路由文件 ↔ 接口分组映射**：
- `api/auth.py` → 认证与会话（`API-01` ~ `API-03`）
- `api/ingest.py` → 事件接入（`API-04`）
- `api/cases.py` → 案件审核与协作（`API-05` ~ `API-14`）
- `api/simulate.py` → 事件仿真（`API-15` ~ `API-16`）
- `api/dashboard.py` → 态势大盘（`API-17` ~ `API-18`）
- `api/rules.py` → 规则与阈值（`API-19` ~ `API-26`）
- `api/lists.py` → 名单库（`API-27` ~ `API-32`）
- `api/audit.py` → 审计日志中心（`API-33` ~ `API-35`）
- `api/system.py` → 系统与账号（`API-36` ~ `API-37`）

### 3.3 前端代码结构（`frontend/`）

```text
frontend/src/
├── main.js                       # 前端应用入口，挂载 Vue、Pinia、Router 与 Element Plus
├── App.vue                       # 根组件（router-view）
├── router/
│   └── index.js                  # 路由表与守卫，meta.roles 严格对齐 ui.md §2.2 角色权限矩阵
├── stores/
│   ├── authStore.js              # 当前用户、角色、JWT 令牌及登出清理状态
│   └── dashboardStore.js         # 态势大盘自动刷新开关与刷新间隔设置
├── api/
│   ├── client.js                 # Axios 封装：注入 Authorization 头、request_id 与统一错误码拦截
│   ├── auth.js                   # API-01 ~ API-03
│   ├── cases.js                  # API-05 ~ API-14
│   ├── simulate.js               # API-15 ~ API-16
│   ├── dashboard.js              # API-17 ~ API-18
│   ├── rules.js                  # API-19 ~ API-26
│   ├── lists.js                  # API-27 ~ API-32
│   ├── audit.js                  # API-33 ~ API-35
│   └── system.js                 # API-36 ~ API-37
├── components/                   # 公共组件（共 8 个，文件名与 ui.md 第 6 章一致）
│   ├── CaseStatusTag.vue         # 案件四态标签
│   ├── RiskLevelTag.vue          # 风险等级徽标（low/medium/high）
│   ├── DecisionTag.vue           # 决策动作徽标（pass/review/reject，降级放行虚线样式）
│   ├── MoneyText.vue             # 金额格式化（千分位 + 两位小数）
│   ├── MaskedPhone.vue           # 手机号脱敏，详情区可临时切换明文
│   ├── ChartCard.vue             # 图表卡片（标题/骨架屏/空态/ECharts Resize）
│   ├── AuditDetailDialog.vue     # 审计记录详情弹窗（审计中心与工作台共用）
│   └── ConfirmDialog.vue         # 统一二次确认弹窗
├── page-components/              # 页面私有组件（不属于 ui.md 第 6 章公共组件）
│   ├── RuleAstEditor.vue         # 两层受限条件 AST 可视化编辑器
│   ├── BlacklistConfirmModal.vue # 改判放行后黑名单处理确认弹窗
│   ├── RecoveryResultPanel.vue   # 业务恢复批次状态与逐项明细面板
│   ├── AuditTimeline.vue         # 案件级/规则级审计留痕时间线
│   └── KpiCard.vue               # 大盘指标卡
├── composables/                  # 组合式函数（格式化、权限校验、轮询生命周期）
├── layouts/
│   └── MainLayout.vue            # 顶部栏 + 侧边菜单 + 内容区主布局
├── mock/                         # 仅页面联调用的静态样本
├── pages/                        # 登录页 + 6 个一级页 + 规则编辑页 + 403 页
│   ├── LoginPage.vue             # 登录页（UI 4.1）
│   ├── DashboardPage.vue         # 风控态势大盘（UI 4.2）
│   ├── CaseWorkbenchPage.vue     # 风控审核工作台与案件详情（UI 4.3）
│   ├── StrategyConfigPage.vue    # 策略与规则配置：规则集 / 多维名单库两标签页（UI 4.4）
│   ├── RuleEditPage.vue          # 规则编辑子页（UI 4.4 内）
│   ├── SimulatePage.vue          # 事件仿真测试（UI 4.5）
│   ├── AuditLogPage.vue          # 审计日志中心（UI 4.6）
│   ├── SystemConfigPage.vue      # 系统与账号配置（UI 4.7）
│   └── ForbiddenPage.vue         # 403 无权限提示页
└── styles/                       # 全局基础样式与 Element Plus 微调
```

---

## 4. 模块划分、依赖与纯求值核心

### 4.1 调用方向约束

严格遵守单向分层：**`api → services → repositories / domain`**，**禁止**反向依赖（如 `domain` 不得导入 `services`/`repositories`，`repositories` 不得开启 HTTP 异常或调用 `services`）。

### 4.2 逐模块职责、依赖与事务边界

| 模块 | 核心职责 | 对外能力 | 依赖模块 | 可否开事务 |
| --- | --- | --- | --- | --- |
| `domain/evaluator` | 纯规则求值引擎 | `evaluate(features, rules, list_hits, thresholds)` | 仅标准库与 `domain/enums` | **否** |
| `domain/ast_validator` | AST 结构校验 | 校验条件组与操作符 | 仅标准库 | **否** |
| `domain/hash_util` | 摘要与哈希链计算 | `calc_request_hash` / `calc_audit_hash` | 仅标准库 | **否** |
| `repositories/*` | 单表/域 SQL 读写 | 参数化查询与行锁 | `core/database` | **否**（由调用方控制） |
| `services/ingest_service` | 事件接入与 T1/T2/T3 | `ingest_event` | `repositories/*`, `domain/*` | **是**（显式分段事务） |
| `services/simulate_service` | 只读仿真试算 | `run_simulation`, `list_samples` | `repositories/rule_repo`, `list_repo`, `domain/*` | **否**（只读） |
| `services/case_service` | 案件协作/处置/恢复 | 认领/释放/处置/重开/改判/确认/归档 | `repositories/*`, `services/audit_service` | **是**（主事务+逐项短事务） |
| `services/rule_service` | 规则与阈值管理 | CRUD/启停/版本/阈值调整 | `repositories/rule_repo`, `domain/*`, `services/audit_service` | **是** |
| `services/list_service` | 名单与批量导入 | 增改移/导入/模板/分页 | `repositories/list_repo`, `services/audit_service` | **是** |
| `services/dashboard_service` | 大盘与降级监控 | 指标聚合/TOP 10/降级统计 | `repositories/event_repo`, `case_repo` | **否**（只读） |
| `services/audit_service` | 审计写入与验链 | `append_audit`, `verify_chain` | `repositories/audit_repo`, `domain/hash_util` | **是**（并入业务或独立） |
| `services/auth_service` | 身份认证 | `login`, `logout`, `me` | `repositories/user_repo`, `core/security` | **是**（登出递增版本） |
| `services/system_service` | 系统只读查询 | 账号列表/参数查询 | `repositories/user_repo`, `core/config` | **否**（只读） |

### 4.3 纯求值核心复用说明

`domain/evaluator.py` 暴露唯一纯函数签名：

```text
evaluate(features, rules, list_hits, thresholds) -> EvaluationResult
```

- **零外部依赖**：不访问数据库、不发起 HTTP 请求、不读取系统时钟。
- **三端一致复用**：实时判定（T2）、事件仿真（`POST /api/simulate`）与效果验证（`scripts/eval_metrics.py` 读固定特征快照，进程内直调同一函数）均调用同一函数，保证「线上怎么判，仿真/验证就怎么算」。 新规则保存即启用，编辑保留原启停状态，停用规则不参与仿真。
- 实时、仿真与离线统一先筛选。只加载 `enabled=1 AND event_type IN ('all', %s)` 的当前版本，参数为本笔事件类型。过滤后再按 `score DESC, id ASC` 取版本、计数与求值，名单短路也仅记录适用版本。离线使用冻结的事件类型过滤同一份只读规则快照。

---

## 5. 核心流程详细说明

### 5.1 事件接入与实时判定（T1 / T2 / T3）

1. **参数校验**：校验公共必填项（含 `event_no`、`user_id`、`device_id`）及事件专属字段，非法返回 `10001`/`10002`。
2. **解析买家**：按 `buyer_no` 查 `buyers`；不存在直接拒收返回 `20002`（「涉事买家未注册」）。
3. **关联单据校验**：`order_pay`、`after_sale_apply` 引用的 `order_no` 不存在返回 `20003`（「关联订单不存在」）。
4. **T1 事务**（顺序固定）：解析 `buyer_no` → 解析或补建 `devices`（不存在则在本事务内补建，并发以 `uk_device_no` 兜底重查；已存在且 `event_time > last_seen_at` 时更新）→ 计算 `request_hash` 并插入 `risk_event`（遇 `uk_event_no` 冲突时回滚本事务并回查已存在行，不覆盖：同摘要且 `decision IS NOT NULL` 返回首次结果（`idempotent_replay: true`）；异摘要返回 `20001`；`decision IS NULL` 返回 `40003`）→ 写入 `order_create` / `coupon_receive` / `after_sale_apply` 初始业务单据 → 提交。
   - 券名、商品名、券到期时间均为可选补充信息。优先取请求值，再取模拟目录中的对应信息。仍缺名称时用券编码、商品品类作为展示名；无期限配置时，仅演示券按事件发生时刻加 30 天生成模拟到期时间，显式期限须晚于事件时间。以上为演示数据约定，不改变 PRD 必填集。补齐只用于写模拟单据，不回写原始请求，也不把补出的值加入幂等摘要。
5. **T2 事务**：
   - 特征聚合查询不按 `decision` 过滤（注册 IP 聚集统一查 `buyers.reg_ip`）。
   - 名单命中（黑优先拦截 > 白直接放行 > 灰 +30）与规则求值（`score DESC, id ASC`，封顶 100）复用 `domain/evaluator.py`。
   - 共用 3000 ms 截止时间，名单、配置读取及求值完成后均检查，超时先回滚再兜底。判定结束与建案之间固化耗时，首次是否建案由新建分支决定，T2/T3 随事件保存 `case_created`。
   - **合并建案规则**：`review` 按 `(buyer_id, event_type, source='system_review', status IN ('pending_review', 'reviewing'), first_event_time)` 在 1 小时左闭右开窗口内筛选候选，排序 **`ORDER BY first_event_time DESC, id ASC LIMIT 1`**；合并时**保留原认领人、风险等级取最高、评分取最新**，`event_count + 1` 并更新 `last_event_time`；无候选则新建。`reject` 一律独立新建 `system_auto_reject` 案件（`status='resolved'`）。
6. **T3 事务（异常/超时/`simulate_fault` 兜底）**：回滚 T2，独立提交：
   - **Fail-Open（降级放行，3 类）**：`login`、`coupon_receive`、`order_create` → 写 `decision='pass'`、`degraded=1`、`fault_type='timeout'/'exception'`（`login` 仍追加 `login_history`）。
   - **Fail-Closed（兜底转人审，2 类）**：`order_pay`、`after_sale_apply` → 写 `decision='review'`、`degraded=0`、`fault_type='timeout'/'exception'`、`risk_score=NULL`，建 `system_review` 案件（`risk_score=0`）。

### 5.2 案件审核、认领校验与协作锁定

- 所有写操作必传 `round_no`，不等 `risk_case.current_round` 返回 `40001`。
- **认领（`claim`）校验**：仅 `status='pending_review'` 可抢锁；**若为重开案件（`last_reopen_by IS NOT NULL`），必须校验当前操作人 `!= risk_case.last_reopen_by`**（否则返回 `30008`「重开与认领/改判人不得相同」）。
- 仅「重开复核」使 `current_round + 1` 并写 `case_actions`（`reopen`）；认领与释放仅更新 `risk_case` 锁字段。
- 处置/改判语义一致且恢复已收尾 → 返回原结果（`idempotent_replay: true`）；语义不一致 → `40004`；改判放行且 `finished_at IS NULL` → 就地续办剩余 `recovery_items`。

### 5.3 名单三态与重激活、黑名单确认与恢复矩阵

- 名单物理 `status` 仅存 `active`/`removed`，`expired` 读时派生为 `effective_status`；同键已失效/已移出记录在单条新增、批量导入与拦截并拉黑三处共用就地重激活规则。
- 改判放行 `case_actions` 行 `id` 即 `confirm_batch_id`，候选仅限本案关联事件直接出现的 5 维生效黑名单主体；存在 `pending` 批次或未收尾恢复批次均禁止归档。
- `login` 在 T2 放行（含降级放行）、处置放行、改判放行时追加 `login_history`（`uk_source_event` 防重）；`orders` 仅在 `status='created'` 时切换并记 `pre_risk_status='created'`，恢复前校验同 `biz_no` 无其他未解除风险事件。
- 恢复逐项判定（PRD 8.8）：订单 `suspended` / `cancelled_by_risk` → 恢复为 `pre_risk_status`（`recovered`），`created` / `paid_shipping` / `completed` / `cancelled_by_user` → `not_required`，`closed_timeout` 或对象不存在 → `failed`；券 `suspended` / `invalid_by_risk` → `valid`（未过期时 `recovered`），`used` → `not_required`，`expired` → `failed`；售后 `suspended` / `rejected_by_risk` → `pending_process`（`recovered`），`withdrawn_by_user` / `refund_completed` → `not_required`；登录 `biz_status` 为 `suspended` / `blocked` → `released` 并补写 `login_history`（`recovered`），`normal` / `released` → `not_required`，查无事件 → `failed`。整体：无 `failed` 项 → `success`，存在任一 `failed` → `failed`。
- 人审拦截须在处置事务内将本案挂起的未支付订单从 suspended 转到 cancelled_by_risk，保留 pre_risk_status，不覆盖用户取消或已支付等终态。

---

## 6. 核心枚举字典

| 维度 | 枚举值 | 中文说明 |
| --- | --- | --- |
| 角色 `users.role` | `reviewer` / `strategist` / `admin` | 审核员 / 策略师 / 管理员 |
| 事件类型 `event_type` | `login` / `coupon_receive` / `order_create` / `order_pay` / `after_sale_apply` | 登录 / 领券 / 下单 / 支付 / 售后申请 |
| 判定结论 `decision` / `current_decision` | `pass` / `review` / `reject` | 放行 / 转人审 / 拦截 |
| 事件业务态 `risk_event.biz_status` | `normal` / `suspended` / `blocked` / `released` | 正常 / 挂起 / 拦截 / 已释放 |
| 风险等级 `risk_level` | `low` / `medium` / `high` | 低 / 中 / 高 |
| 故障类型 `fault_type` | `timeout` / `exception` | 判定超时 / 判定异常 |
| 规则变更类型 `change_type` | `create` / `edit` / `toggle` | 新建 / 编辑 / 启停切换 |
| 验证方式 `verify_method` | `simulation` / `replay` / `experience` | 仿真试算 / 历史回放 / 专家经验 |
| 案件来源 `risk_case.source` | `system_auto_reject` / `system_review` | 系统自动拦截 / 系统转人审 |
| 案件四态 `risk_case.status` | `pending_review` / `reviewing` / `resolved` / `archived` | 待审 / 审核中 / 已处置 / 已归档 |
| 案件结论 `conclusion` | `auto_reject` / `manual_pass` / `manual_reject` / `manual_reject_blacklist` | 自动拦截 / 人工放行 / 人工拦截 / 拦截并拉黑 |
| 案件动作 `case_actions.action_type` | `reopen` / `manual_dispose` / `reverse` / `archive` | 重开 / 常规处置 / 改判 / 归档 |
| 审计 9 类 `audit_log.action_type` | `reopen` / `reverse` / `biz_recover` / `blacklist_remove` / `archive` / `rule_change` / `threshold_change` / `manual_dispose` / `list_import` | 重开 / 改判 / 业务恢复 / 黑名单移出 / 归档 / 规则变更 / 阈值变更 / 人工处置 / 批量导入 |
| 名单类型 `list_entry.list_type` | `black` / `white` / `grey` | 黑名单 / 白名单 / 灰名单 |
| 名单维度 `dimension` | `user` / `phone` / `ip` / `device` / `address` | 买家编号 / 手机号 / IP / 设备编号 / 收货地址 |
| 名单物理态 / 派生三态 | `active`/`removed` ；派生 `active`/`expired`/`removed` | 生效中 / 已失效 / 已移出 |
| 黑名单确认态 | `not_required` / `pending` / `confirmed` | 无需确认 / 待确认 / 已确认 |
| 恢复对象类型 / 单项结果 / 整体结果 | `order`/`coupon`/`after_sale`/`login`；`recovered`/`not_required`/`failed`；`success`/`failed` | 恢复对象 / 单项三分类 / 整体两态 |

---

## 7. 接口分组总览（`API-01` ~ `API-37`）

| 编号 | Method & Path | 允许角色 | 用途 | 对应 UI / 脚本 | 归属 Router |
| --- | --- | --- | --- | --- | --- |
| `API-01` | `POST /api/auth/login` | 公开 | 账号密码登录获取 JWT | 登录页 / 造数脚本 | `api/auth.py` |
| `API-02` | `POST /api/auth/logout` | 任一已登录 | 登出并递增 `token_version` | 顶部栏 | `api/auth.py` |
| `API-03` | `GET /api/auth/me` | 任一已登录 | 获取当前登录用户信息与角色 | 全局初始化 | `api/auth.py` |
| `API-04` | `POST /api/events/ingest` | 任一已登录（脚本用 `admin_a`） | 接入风险事件并执行 T1/T2/T3 | `simulate_events.py` | `api/ingest.py` |
| `API-05` | `GET /api/cases` | `reviewer` | 工作台队列列表、筛选、计数与快捷视图 | UI 4.3 审核工作台 | `api/cases.py` |
| `API-06` | `GET /api/cases/{case_no}` | `reviewer` | 案件详情聚合（含原判定规则快照） | UI 4.3 案件详情 | `api/cases.py` |
| `API-07` | `GET /api/cases/{case_no}/audit-trail` | `reviewer` | 案件级审计轨迹时间线 | UI 4.3 案件详情 | `api/cases.py` |
| `API-08` | `POST /api/cases/{case_no}/claim` | `reviewer` | 开始审核（认领抢锁） | UI 4.3 审核工作台 | `api/cases.py` |
| `API-09` | `POST /api/cases/{case_no}/release` | `reviewer` | 释放回待审 | UI 4.3 案件详情 | `api/cases.py` |
| `API-10` | `POST /api/cases/{case_no}/dispose` | `reviewer` | 常规人工处置（放行/拦截/拉黑） | UI 4.3 案件详情 | `api/cases.py` |
| `API-11` | `POST /api/cases/{case_no}/reopen` | `reviewer` | 重开复核（轮次 +1） | UI 4.3 案件详情 | `api/cases.py` |
| `API-12` | `POST /api/cases/{case_no}/reverse` | `reviewer` | 改判与恢复中断续办 | UI 4.3 案件详情 | `api/cases.py` |
| `API-13` | `POST /api/cases/{case_no}/blacklist-confirm` | `reviewer` | 改判放行后黑名单处理确认 | UI 4.3 确认弹窗 | `api/cases.py` |
| `API-14` | `POST /api/cases/{case_no}/archive` | `reviewer` | 手动归档 | UI 4.3 案件详情 | `api/cases.py` |
| `API-15` | `POST /api/simulate` | `reviewer` / `strategist` | 事件仿真试算（只读） | UI 4.5 事件仿真 | `api/simulate.py` |
| `API-16` | `GET /api/simulate/samples` | `reviewer` / `strategist` | 获取典型仿真样本列表 | UI 4.5 事件仿真 | `api/simulate.py` |
| `API-17` | `GET /api/dashboard/overview` | 任一已登录 | 态势大盘核心指标与 TOP 10 | UI 4.2 态势大盘 | `api/dashboard.py` |
| `API-18` | `GET /api/dashboard/degrade` | 任一已登录 | 降级放行与兜底监控统计 | UI 4.2 态势大盘 | `api/dashboard.py` |
| `API-19` | `GET /api/rules` | `strategist` | 规则列表分页查询 | UI 4.4 策略与规则配置 | `api/rules.py` |
| `API-20` | `GET /api/rules/{id}` | `strategist` | 规则详情查询 | UI 4.4 规则编辑 | `api/rules.py` |
| `API-21` | `POST /api/rules` | `strategist` | 新增规则（保存即启用） | UI 4.4 规则编辑 | `api/rules.py` |
| `API-22` | `PUT /api/rules/{id}` | `strategist` | 编辑规则（乐观锁 `version`） | UI 4.4 规则编辑 | `api/rules.py` |
| `API-23` | `POST /api/rules/{id}/toggle` | `strategist` | 规则启用/停用切换 | UI 4.4 策略与规则配置 | `api/rules.py` |
| `API-24` | `GET /api/rules/{id}/versions` | `strategist` | 规则历史版本快照时间线 | UI 4.4 规则编辑 | `api/rules.py` |
| `API-25` | `GET /api/thresholds` | `strategist` | 获取当前全局阈值配置 | UI 4.4 策略与规则配置 | `api/rules.py` |
| `API-26` | `PUT /api/thresholds` | `strategist` | 更新全局人审/拦截阈值 | UI 4.4 策略与规则配置 | `api/rules.py` |
| `API-27` | `GET /api/lists` | `strategist` | 黑白灰名单分页筛选（含派生三态） | UI 4.4 名单管理 | `api/lists.py` |
| `API-28` | `POST /api/lists` | `strategist` | 单条新增名单（支持失效/移出重激活） | UI 4.4 名单管理 | `api/lists.py` |
| `API-29` | `PUT /api/lists/{id}` | `strategist` | 编辑生效中名单（过期/移出禁止） | UI 4.4 名单管理 | `api/lists.py` |
| `API-30` | `POST /api/lists/{id}/remove` | `strategist` | 逻辑移出名单 | UI 4.4 名单管理 | `api/lists.py` |
| `API-31` | `POST /api/lists/import` | `strategist` | 批量原子导入名单 | UI 4.4 名单管理 | `api/lists.py` |
| `API-32` | `GET /api/lists/import-template` | `strategist` | 下载名单批量导入模板 | UI 4.4 名单管理 | `api/lists.py` |
| `API-33` | `GET /api/audit-logs` | `admin` | 全局审计日志分页筛选 | UI 4.6 审计中心 | `api/audit.py` |
| `API-34` | `GET /api/audit-logs/{id}` | `admin` | 单条审计日志详情（含快照） | UI 4.6 审计中心 | `api/audit.py` |
| `API-35` | `GET /api/audit-logs/verify` | `admin` | 校验全局审计哈希链完整性 | UI 4.6 审计中心 | `api/audit.py` |
| `API-36` | `GET /api/system/accounts` | `admin` | 系统只读账号列表 | UI 4.7 系统与账号配置 | `api/system.py` |
| `API-37` | `GET /api/system/params` | `admin` | 系统运行参数只读查询 | UI 4.7 系统与账号配置 | `api/system.py` |

---

## 8. 全局错误码总表

| HTTP 状态 | 错误码 | 说明 | 触发场景 |
| --- | --- | --- | --- |
| 200 | `0` | `ok` | 成功（含幂等重放 `idempotent_replay: true`） |
| 200 | `10001` | 参数缺失或格式非法 | 必填缺失、`event_no` 超 32 位、编号含非法字符、时间/金额非法、确认条目不全 |
| 200 | `10002` | 枚举值非法 | 枚举字段不在合法集合内 |
| 200 | `10003` | 规则 AST 或阈值不合法 | 条件组超限或未满足 `0 < review < reject < 100` |
| 200 | `20001` | 同事件号请求内容不一致 | `event_no` 已存在且 `request_hash` 不同 |
| 200 | `20002` | 涉事买家未注册 | `buyer_no` 在 `buyers` 中不存在 |
| 200 | `20003` | 关联订单不存在 | `order_pay` / `after_sale_apply` 的 `order_no` 不存在 |
| 200 | `20004` | 名单已存在 | 单条新增同键已生效（`effective_status='active'`） |
| 200 | `20005` | 批量导入校验失败 | 批内重复、格式错误或库内已生效同键 |
| 200 | `20006` | 规则编码已存在 | 新增规则 `rule_code` 冲突 |
| 200 | `30001` | 案件不存在 | 查无该案件 |
| 200 | `30002` | 案件当前状态不允许该操作 | 如非 `reviewing` 处置、非 `resolved` 重开/归档 |
| 200 | `30003` | 动作与案件来源/轮次不匹配 | 来源与处置/改判类型不匹配 |
| 200 | `30004` | 黑名单确认批次不存在或已处理 | `confirm_batch_id` 无效或状态非 `pending` |
| 200 | `30005` | 存在待处理的黑名单确认 | 归档时存在 `pending` 确认批次 |
| 200 | `30006` | 存在未完成的业务恢复 | 归档时存在 `finished_at IS NULL` 的恢复批次 |
| 200 | `30007` | 已归档案件不可操作 | 对 `archived` 案件执行重开/改判/确认 |
| 200 | `30008` | 重开与认领/改判人不得相同 | 当前操作人等于 `risk_case.last_reopen_by` |
| 200 | `30009` | 名单当前状态不可编辑 | 对 `expired` 或 `removed` 名单执行编辑 |
| 200 | `40001` | 案件轮次已变化，请刷新后重试 | `round_no != risk_case.current_round` |
| 200 | `40002` | 案件已被其他审核员认领 | 并发认领失败或非持有人处置/释放 |
| 200 | `40003` | 事件正在判定中，请稍后重试 | `event_no` 已存在且 `decision IS NULL` |
| 200 | `40004` | 同轮次已提交不同处置内容 | 同轮次同类动作语义（结论或加黑集合）不一致 |
| 200 | `40005` | 黑名单条目状态已变化，请刷新后重新确认 | 确认移出时目标条目非生效黑名单 |
| 200 | `40006` | 规则或阈值版本冲突 | 编辑规则或修改阈值时乐观锁 `version` 不匹配 |
| 401 | `30101` | 未登录或缺少令牌 | 请求未携带 `Authorization: Bearer` 头 |
| 401 | `30102` | 令牌失效或已过期 | JWT 签名无效、过期或 `token_version` 不匹配 |
| 401 | `30103` | 账号已停用 | `users.status != 'active'` |
| 401 | `30104` | 用户名或密码错误 | 登录凭证校验失败 |
| 403 | `30201` | 无权限访问该资源 | 当前账号角色不在接口允许列表内 |
| 404 | `30301` | 请求资源不存在 | 规则/名单/审计记录或路由不存在 |
| 500 | `50001` | 系统未捕获异常 | 服务内部未知错误 |
| 500 | `50002` | 数据库不可用 | 数据库连接失败或查询超时 |
| 500 | `50003` | 兜底事务写入失败 | T3 回滚后兜底记录仍写入失败 |

---

## 9. 本阶段已定 vs 留给详细设计

- **本阶段已定**：20 张表 DDL 与索引、8 项跨文档决策（C-01 ~ C-08）、后端/前端文件级结构、`API-01` ~ `API-37` 编号与权限边界、全量错误码表、纯求值 `evaluate` 边界、事务加锁顺序与恢复矩阵。
- **留给详细设计/编码阶段**：具体 SQL 语句实现细节、14 项特征聚合 SQL 调优、前端组件样式与图表配色、造数脚本 `simulate_events.py` 的事件剧本编排。

---

## 10. 冲突与缺口记录表

| 编号 | 位置 / 来源对比 | 矛盾点 / 缺口 | 本期定稿方案 | 定稿依据 | 后续动作 |
| --- | --- | --- | --- | --- | --- |
| C-01 | PRD V1.6 vs `architecture.md` §8.4 / §8.6 | 原 PRD V1.5 D-28 称不做事件幂等且由系统生成事件号 | **PRD V1.6 已修订对齐**：调用方必填传入 `event_no`（`<=32`），`risk_event` 增 `request_hash`（SHA-256 规范化摘要）做事件号级幂等，响应带 `idempotent_replay` | T1/T2/T3 与回执丢失对账依赖稳定事件号 | 已闭环 |
| C-02 | `architecture.md` §6.1 vs PRD / `ui.md` | 库内主键为 `BIGINT`，界面与接入为字符串编号 | 库内一律存 `BIGINT UNSIGNED`；接口层传/返字符串编号并并列返回主键；买家/订单缺失返回 `20002`/`20003`，新设备 T1 补建 | 兼顾索引性能与前端展示语义 | 无 |
| C-03 | 20 张表约束 vs `login` 限制与 `order_pay` 恢复 | 无独立 `login_restrictions` 与 `payments` 表 | `risk_event` 增可变列与 `biz_no`；`login_history` 增唯一可空 `source_event_id`；`orders` 增 `pre_risk_status` | 零增表支撑三次登录追加与跨事件锁定恢复 | 无 |
| C-04 | `list_entry` 唯一键 vs `ui.md` §4.4 | `expired`/`removed` 不可编辑，重录同键易冲突 | 物理 `status` 仅存 `active`/`removed`，`expired` 读时派生；失效/移出同键走就地重激活原行 | 保留唯一键并消除永久无法拉黑死锁 | 无 |
| C-05 | 改判放行黑名单确认 vs 无独立批次表 | 需批次锚点与归档前校验 | 复用改判行 `case_actions`（`reverse`），增 `blacklist_confirm_*` 三列 | 候选仅限本案直接关联 5 维生效黑名单主体 | 无 |
| C-06 | `risk_event.current_decision` 可空性 | T1 插入时尚未判定 | 允许 T1 暂为 `NULL`，由 T2/T3 回填初值 | 与 `decision IS NULL` 语义对齐 | 无 |
| C-07 | `case_actions` 唯一键 `uk_case_round_action` | 认领与释放同轮可多次发生 | `case_actions` 仅写 `reopen`/`manual_dispose`/`reverse`/`archive`；认领与释放仅更新 `risk_case` 锁字段 | 保证唯一索引成立 | 无 |
| C-08 | 总纲 §6.2 `buyers.ip` vs `schema.sql` `buyers.reg_ip` | 字段命名笔误 | 后续特征 SQL 统一使用 **`buyers.reg_ip`** | 与已通过的 `schema.sql` 保持一致 | 无 |