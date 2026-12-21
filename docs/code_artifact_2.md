# 电商风险控制系统 — 接口契约文档（`docs/api-contract.md`）

**文档版本**：V1.2（校验修订）
**对应 DDL**：`sql/schema.sql`（20 张表，MySQL 8.0+ / InnoDB / `utf8mb4_0900_ai_ci`）
**对应设计文档**：`docs/module-design.md` V1.2（`API-01` ~ `API-37`、统一约定、错误码总表）
**对齐依据**：`architecture.md` 总纲、`prd.md` V1.6、`ui.md` V1.3
**协议与编码**：HTTP/1.1 + JSON（UTF-8）；除登录外所有接口需 `Authorization: Bearer <token>`；业务结果一律 HTTP 200 由 `code` 区分，仅 401 / 403 / 404 / 500 使用对应 HTTP 状态码

---

## 1. 通用约定

### 1.1 统一响应信封

```json
{
  "code": 0,
  "message": "ok",
  "data": {},
  "request_id": "req_20261221174001_a1b2c3"
}
```

- 成功 `code = 0`、`message = "ok"`；失败 `code` 为非零 5 位整数，`message` 为可读中文，`data` 可为 `null` 或携带明细的对象：
  - 批量导入校验失败（`20005`）：`data.errors` 为错误行数组；
  - 规则/阈值版本冲突（`40006`）：`data.latest_version` 为服务端最新版本、`data.your_version` 为请求携带版本；
  - 其它失败默认 `data: null`。
- `request_id`：请求头带合法 `X-Request-Id` 则沿用，否则后端生成 `req_YYYYMMDDHHmmss_<6位随机>`；同时写入响应头 `X-Request-Id`、响应体 `request_id`，并透传至 `audit_log.request_id`。
- 除 `GET /api/lists/import-template`（文件流）外，所有接口均返回本信封。

### 1.2 认证与鉴权

- `POST /api/auth/login` 外，全部接口（含 `POST /api/events/ingest`）必须携带 `Authorization: Bearer <token>`。
- Token：PyJWT HS256 单 Access Token，有效期 8 小时（`expires_in: 28800`），载荷仅 `{sub, tv, iat, exp}`。
- 每次请求校验：令牌签名与有效期 → 按 `username` 点查 `users` → `status='active'` 且 `tv == token_version`；角色以库中 `role` 为准。
- 认证失败统一 HTTP 401 + `code`（`30101` 未登录/缺少令牌、`30102` 令牌失效或过期、`30103` 账号已停用；登录密码错为 `30104`）；角色不匹配 HTTP 403 + `30201`；资源不存在 HTTP 404 + `30301`。
- 造数脚本使用 `admin_a`（或任一预置账号）登录获取令牌后调用 `POST /api/events/ingest`；前端页面不暴露事件接入入口。

### 1.3 数据格式、分页与排序

- **时间**：接口入参与出参一律北京时间（UTC+8）字符串 `YYYY-MM-DD HH:mm:ss`；库内 `DATETIME(3)` 存 UTC。榜单、趋势桶标签等展示时间同样为北京时间。
- **日期型入参**（名单 `expire_at`）：接受 `YYYY-MM-DD`（按当日 `23:59:59` 北京时间）或 `YYYY-MM-DD HH:mm:ss`；`null` 表示永久有效。
- **金额**：字符串两位小数，如 `"2500.00"`；比率为保留两位小数的数值（如 `8.42` 表示 8.42%）。
- **主键与业务编号**：主键字段为数值（`case_id` / `event_id` / `rule_id` / `buyer_id` / `device_id` 等）；业务编号为字符串（`case_no` / `event_no` / `buyer_no` / `device_no` / `order_no` 等）并列返回。
- **内部操作人**：`user_id` 仅指 `users.id`（配合 `username` / `display_name`），买家标识一律用 `buyer_id` / `buyer_no`。
- **分页**：列表接口 query 参数 `page`（默认 1）、`page_size`（默认 20、最大 100）；响应 `data` 为 `{ "list": [...], "total": 0, "page": 1, "page_size": 20 }`。
- **排序例外**：案件工作台 `created_at DESC, id DESC`；规则列表 `enabled DESC, score DESC, id ASC`；名单库 `created_at DESC, id DESC`；规则版本 `version DESC`；审计日志 `created_at DESC, id DESC`；案件内事件 `event_time ASC, id ASC`；大盘滚屏 `event_time DESC, id DESC`。
- **案件轮次**：`API-08` ~ `API-12`、`API-14` 的请求体**必传 `round_no`**，必须等于 `risk_case.current_round`，否则 `40001`。`API-13` 以 `confirm_batch_id` 锚定，不传 `round_no`。
- **脱敏**：列表与画像默认返回脱敏手机号（`phone_masked`，如 `138****1111`）；`API-06` 案件详情额外返回完整 `phone` 供审核员查看（仅 `reviewer`）。`password_hash`、`token_version` 永不返回。

### 1.4 接口总表（`API-01` ~ `API-37`）

| 编号 | 方法与路径 | 允许角色 | 用途 | 对应 UI / 脚本 |
| --- | --- | --- | --- | --- |
| `API-01` | `POST /api/auth/login` | 公开 | 账号密码登录获取 JWT | UI 4.1 / 造数脚本 |
| `API-02` | `POST /api/auth/logout` | 任一已登录 | 登出并递增 `token_version` | 顶部栏 |
| `API-03` | `GET /api/auth/me` | 任一已登录 | 当前登录用户信息与角色 | 全局初始化 |
| `API-04` | `POST /api/events/ingest` | 任一已登录（脚本用 `admin_a`） | 接入风险事件并执行 T1/T2/T3 | `simulate_events.py` |
| `API-05` | `GET /api/cases` | `reviewer` | 工作台案件列表、筛选、计数与快捷视图 | UI 4.3 |
| `API-06` | `GET /api/cases/{case_no}` | `reviewer` | 案件详情聚合（画像、事件证据、图谱、恢复、待确认批次、原判定规则快照） | UI 4.3 |
| `API-07` | `GET /api/cases/{case_no}/audit-trail` | `reviewer` | 案件级审计轨迹时间线 | UI 4.3 |
| `API-08` | `POST /api/cases/{case_no}/claim` | `reviewer` | 开始审核（认领抢锁） | UI 4.3 |
| `API-09` | `POST /api/cases/{case_no}/release` | `reviewer` | 释放回待审 | UI 4.3 |
| `API-10` | `POST /api/cases/{case_no}/dispose` | `reviewer` | 常规人工处置（放行 / 拦截 / 拦截并拉黑） | UI 4.3 |
| `API-11` | `POST /api/cases/{case_no}/reopen` | `reviewer` | 重开复核（轮次 +1） | UI 4.3 |
| `API-12` | `POST /api/cases/{case_no}/reverse` | `reviewer` | 改判与恢复中断续办 | UI 4.3 |
| `API-13` | `POST /api/cases/{case_no}/blacklist-confirm` | `reviewer` | 改判放行后黑名单处理确认 | UI 4.3 |
| `API-14` | `POST /api/cases/{case_no}/archive` | `reviewer` | 手动归档 | UI 4.3 |
| `API-15` | `POST /api/simulate` | `reviewer` / `strategist` | 事件仿真试算（只读） | UI 4.5 |
| `API-16` | `GET /api/simulate/samples` | `reviewer` / `strategist` | 历史样本快照列表 | UI 4.5 |
| `API-17` | `GET /api/dashboard/overview` | 任一已登录 | 业务态势指标、趋势、分布、TOP 10、滚屏 | UI 4.2 |
| `API-18` | `GET /api/dashboard/degrade` | 任一已登录 | 降级放行次数与异常兜底明细 | UI 4.2 |
| `API-19` | `GET /api/rules` | `strategist` | 规则列表分页查询 | UI 4.4 |
| `API-20` | `GET /api/rules/{id}` | `strategist` | 规则详情（含条件 AST） | UI 4.4 |
| `API-21` | `POST /api/rules` | `strategist` | 新增规则（保存即启用） | UI 4.4 |
| `API-22` | `PUT /api/rules/{id}` | `strategist` | 编辑规则（乐观锁 `version`） | UI 4.4 |
| `API-23` | `POST /api/rules/{id}/toggle` | `strategist` | 规则启用 / 停用 | UI 4.4 |
| `API-24` | `GET /api/rules/{id}/versions` | `strategist` | 规则变更留痕 / 版本时间线 | UI 4.4 |
| `API-25` | `GET /api/thresholds` | `strategist` | 读取当前全局阈值 | UI 4.4 |
| `API-26` | `PUT /api/thresholds` | `strategist` | 修改全局人审 / 拦截阈值 | UI 4.4 |
| `API-27` | `GET /api/lists` | `strategist` | 名单分页筛选（派生三态） | UI 4.4 |
| `API-28` | `POST /api/lists` | `strategist` | 单条新增名单（失效 / 移出同键重激活） | UI 4.4 |
| `API-29` | `PUT /api/lists/{id}` | `strategist` | 编辑生效中名单 | UI 4.4 |
| `API-30` | `POST /api/lists/{id}/remove` | `strategist` | 逻辑移出名单 | UI 4.4 |
| `API-31` | `POST /api/lists/import` | `strategist` | 批量原子导入名单 | UI 4.4 |
| `API-32` | `GET /api/lists/import-template` | `strategist` | 下载 5 列导入模板（CSV） | UI 4.4 |
| `API-33` | `GET /api/audit-logs` | `admin` | 全局审计日志分页筛选 | UI 4.6 |
| `API-34` | `GET /api/audit-logs/{id}` | `admin` | 单条审计详情（含前后快照） | UI 4.6 |
| `API-35` | `GET /api/audit-logs/verify` | `admin` | 校验审计哈希链完整性 | UI 4.6 / 运维核验 |
| `API-36` | `GET /api/system/accounts` | `admin` | 预置账号只读列表 | UI 4.7 |
| `API-37` | `GET /api/system/params` | `admin` | 系统运行参数只读查询 | UI 4.7 |

> 通用错误码说明：除 `API-01` 外，以下错误码默认适用于所有接口，各接口「错误码」小节不再重复：`30101` 未登录或缺少令牌（HTTP 401）、`30102` 令牌失效或已过期（401）、`30103` 账号已停用（401）、`30201` 无权限（403）、`50001` 系统未捕获异常（500）、`50002` 数据库不可用（500）、`50003` 兜底事务写入失败（500）。`API-01` 适用 `10001`、`30104`、`30103`、`50001`、`50002`。

### 1.5 公共数据结构（响应与请求复用）

**`Page`**：`{ "list": [...], "total": number, "page": number, "page_size": number }`

**`CaseListItem`**（`API-05`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case_id` | int | 案件主键 |
| `case_no` | string | 案件业务编号（如 `CASE202612210001`） |
| `buyer_id` | int | 涉事买家主键 |
| `buyer_no` | string | 涉事买家业务编号 |
| `event_type` | enum | 所属事件类型（五类之一） |
| `source` | enum | `system_auto_reject` / `system_review` |
| `status` | enum | 案件四态 `pending_review` / `reviewing` / `resolved` / `archived` |
| `current_round` | int | 当前审核轮次 |
| `risk_level` | enum | `low` / `medium` / `high` |
| `risk_score` | int | 案件评分（0~100，合并取最新事件；兜底转人审记 0） |
| `event_count` | int | 案件下事件条数 |
| `first_event_time` | string | 首条事件时间（北京时间） |
| `last_event_time` | string | 最新事件时间（北京时间） |
| `claimed_by` | int \| null | 当前认领人 `users.id` |
| `claimed_by_name` | string \| null | 认领人显示姓名 |
| `original_conclusion` | enum \| null | 原审核结论 |
| `final_conclusion` | enum \| null | 当前最终结论 |

**`EventItem`**（`API-06` 案件内事件 + 证据，逐事件切换的数据源）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `event_id` / `event_no` | int / string | 事件主键 / 事件编号 |
| `event_type` | enum | 五类事件之一 |
| `event_time` | string | 业务事件发生时间（北京时间） |
| `device_id` / `device_no` | int / string | 操作设备 |
| `ip` | string | 操作来源 IP |
| `biz_no` | string \| null | 关联业务单据编号（`login` 为 null） |
| `subject_amount` | string | 标的面额（`"0.00"` / 券面额 / 订单或支付金额 / 退款金额） |
| `decision` | enum | 首次判定固化结论（`pass` / `review` / `reject`） |
| `current_decision` | enum | 当前有效结论（处置 / 改判后可变；大盘资损估值读此列） |
| `risk_score` | int \| null | 固化风险评分（兜底为 null） |
| `risk_level` | enum \| null | 固化风险等级 |
| `degraded` | bool | 是否降级放行（Fail-Open） |
| `fault_type` | enum \| null | `timeout` / `exception` |
| `biz_status` | enum | 事件级业务处置态 `normal` / `suspended` / `blocked` / `released` |
| `biz_updated_at` | string | 事件业务态最近更新时间（北京时间） |
| `judged_at` | string \| null | 判定 / 兜底回填完成时间（北京时间） |
| `judge_ms` | int \| null | T2 判定耗时（毫秒） |
| `feature_snapshot` | object \| null | 14 项特征快照（键为特征名，值为判定时刻取值；兜底为 null） |
| `list_basis` | object \| null | `{ "black": [命中条目], "white": [...], "grey": [...], "grey_score": 30\|0, "short_circuit": "black"\|"white"\|null }`，条目含 `list_entry_id` / `dimension` / `value` |
| `hit_rules` | array | 命中规则明细（来自 `event_hits`）：`[{ rule_id, rule_code, rule_name, rule_version_id, version, score, matched_groups: [{ group_no, conditions: [{ feature, actual_value, op, compare_value }] }] }]` |
| `rule_version_ids` | array\<int\> \| null | 判定时刻生效规则版本 ID 集合 |
| `rule_snapshot` | array | 判定时刻规则快照（供「查看当时规则快照」）：`[{ rule_version_id, rule_id, rule_code, rule_name, version, score, enabled, conditions }]` |
| `version_diff_warning` | bool | 按本事件对应的适用规则版本集合和阈值比较，无可比证据为 false。仅在重开复核且选中项存在差异时显示警示 |
| `thresholds` | object \| null | 判定时刻阈值 `{ "review": 60, "reject": 80 }` |
| `biz_doc` | object \| null | 关联业务单据摘要 `{ biz_type: "order"\|"coupon"\|"after_sale"\|null, biz_no, status（业务侧当前状态）, amount, pay_status, expire_at, order_no }`；`login` 为 null |

**`GraphView`**（一跳关联实体图谱，`API-06`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `center` | object | `{ node_id, node_type: "buyer", label }` |
| `nodes` | array | 节点列表（含中心，最多 20 个）：`{ node_id, node_type: "buyer"\|"device"\|"ip"\|"address"\|"phone", value, label, relation_types: ["same_device"\|"same_ip"\|"same_address"\|"same_phone"], event_count, last_related_at, is_center }` |
| `edges` | array | 边列表：`{ source, target, relation_type, event_count }`（`source`/`target` 为 `node_id`） |
| `truncated` | bool | 是否因超过 20 节点被截取 |
| `total_nodes` | int | 截取前总节点数（含中心） |

注册设备与注册 IP 均参与，注册事实不增加事件计数。中心、实体与账号合计最多 20，超限只保留完整路径与端点。


> `node_id` 规则：`buyer:{buyer_no}`、`device:{device_no}`、`ip:{ip}`、`address:{address}`、`phone:{phone}`。节点按「共享实体类型数降序 → 关联事件数降序 → 最近关联时间降序 → 账号编号升序」截取，中心必保留。

**`RecoveryBatchView`**（恢复批次，`API-06` / `API-12`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `batch_id` / `batch_no` | int / string | 批次主键 / 批次编号 |
| `case_action_id` | int | 触发批次 `case_actions.id` |
| `status` | enum | `in_progress`（`finished_at` 为空）/ `success` / `failed` |
| `overall_result` | enum \| null | `success` / `failed`；未收尾为 null |
| `finished_at` | string \| null | 收尾时间（北京时间） |
| `total_count` / `recovered_count` / `not_required_count` / `failed_count` | int | 对象总数与三分类计数 |
| `initiated_by` / `initiated_by_name` | int / string | 发起改判的审核员 |
| `created_at` | string | 批次创建时间 |
| `items` | array | `[{ item_id, object_type: "order"\|"coupon"\|"after_sale"\|"login", object_no, event_id, event_no, result: null\|"recovered"\|"not_required"\|"failed", reason, processed_at }]` |

**`BlacklistConfirmView`**（黑名单处理确认批次，`API-06` / `API-12`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `confirm_batch_id` | int | 即改判放行 `case_actions.id` |
| `blacklist_confirm_status` | enum | `not_required` / `pending` / `confirmed` |
| `blacklist_confirmed_at` | string \| null | 确认提交时间 |
| `blacklist_confirmed_by` / `blacklist_confirmed_by_name` | int \| null / string \| null | 确认操作人 |
| `items` | array | 候选条目快照：`[{ list_entry_id, dimension, value, list_type: "black", reason, expire_at, created_by, created_by_name, created_at, decision: null\|"keep"\|"remove" }]` |

**`RuleItem`**（规则当前态）与 **`RuleDetail`**（`API-20`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `rule_id` | int | 规则主键 |
| `rule_code` | string | 规则编码（唯一，不可改） |
| `rule_name` | string | 规则名称 |
| `event_type` | enum | `all` / 五类事件之一 |
| `conditions` | object | 两层受限 AST：`{ "groups": [{ "logic": "AND", "conditions": [{ "feature": "...", "op": "...", "value": ... }] }] }`；仅 `API-20` / `API-22` 返回或提交，`API-19` 列表不返回 |
| `score` | int | 命中单项分值（1~100） |
| `enabled` | bool | 是否启用 |
| `version` | int | 当前版本号（从 1 起） |
| `created_by` / `updated_by` | int | 内部账号 `users.id` |
| `created_at` / `updated_at` | string | 北京时间 |

**`RuleVersionItem`**（规则只读版本时间线，`API-24` 及 `API-20` 内快照）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `version_id` | int | `rule_version.id` |
| `rule_id` / `rule_code` / `rule_name` / `event_type` | int / string / string / enum | 快照 |
| `version` | int | 版本号 |
| `change_type` | enum | `create` / `edit` / `toggle` |
| `conditions` | object | 条件 AST 快照 |
| `score` | int | 分值快照 |
| `enabled` | bool | 启停状态快照 |
| `change_reason` | string | 变更原因（5~200 字） |
| `verify_method` | enum | `simulation` / `replay` / `experience` |
| `user_id` / `username` | int / string | 操作人 |
| `created_at` | string | 版本生成时间 |

**`ListEntryItem`**（`API-27` ~ `API-30`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | int | 名单条目主键 |
| `list_type` | enum | `black` / `white` / `grey` |
| `dimension` | enum | `user` / `phone` / `ip` / `device` / `address` |
| `value` | string | 主体值 |
| `reason` | string | 加入 / 重激活原因 |
| `expire_at` | string \| null | 到期时间（北京时间）；null 为永久 |
| `effective_status` | enum | 读时派生：`active` / `expired` / `removed` |
| `created_by` / `created_by_name` | int / string | 加入 / 最近重激活操作人 |
| `created_at` | string | 首次录入或最近重激活时间 |
| `removed_by` / `removed_by_name` | int \| null / string \| null | 移出操作人 |
| `removed_at` / `remove_reason` | string \| null | 移出时间 / 移出原因 |

**`AuditLogItem`**（`API-33`；`API-34` 追加 `prev_hash`、`record_hash`、`before_json`、`after_json`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `audit_id` | int | 审计主键 |
| `chain_seq` | int | 链序号（从 1 连续） |
| `action_type` | enum | 9 类之一：`reopen` / `reverse` / `biz_recover` / `blacklist_remove` / `archive` / `rule_change` / `threshold_change` / `manual_dispose` / `list_import` |
| `user_id` / `username` | int / string | 操作人内部账号 ID 与用户名快照 |
| `object_type` | enum | `case` / `rule` / `threshold` / `list_entry` / `list_import_batch` |
| `object_id` | string | 对象编号（如 `case_no`、`rule_code`、`list_entry.id`、批次号） |
| `summary` | string | 变更摘要（列表展示用，由后端按动作生成） |
| `reason` | string \| null | 操作原因 |
| `request_id` | string | 请求标识 |
| `created_at` | string | 审计写入时间（北京时间） |

**`ThresholdItem`**（`API-25` / `API-26`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `review_threshold` / `reject_threshold` | int | 人审阈值 / 拦截阈值（0 < 人审 < 拦截 < 100） |
| `version` | int | 配置版本号 |
| `change_reason` / `verify_method` | string / enum | 最近一次调整原因 / 验证方式 |
| `pending_case_baseline` | int | 最近一次变更保存瞬间「待审 + 审核中」案件总数基线 |
| `updated_by` / `updated_by_name` | int / string | 最近操作人 |
| `updated_at` | string | 最近更新时间 |

**规则条件 AST 取值白名单**（`API-21` / `API-22` 校验依据，与 `domain/ast_validator.py` 共用）

- 特征仅限 14 个：`user_reg_age_hours`、`same_device_reg_users_24h`、`same_ip_reg_users_24h`、`same_device_coupon_cnt_1h`、`same_ip_coupon_cnt_1h`、`same_user_coupon_cnt_1h`、`same_device_order_cnt_1h`、`same_user_unpaid_order_cnt_24h`、`same_user_login_ip_city_diff`、`same_user_order_pay_cnt_1h`、`same_address_refund_users_30d`、`same_phone_refund_rate_24h`、`same_user_high_value_refund_cnt_7d`、`is_proxy_or_idc_ip`。
- 规则保存和求值按 PRD 8.10 限定运算符。数值型 `> >= < <= ==`，布尔型 `==`，文本或枚举型 `== in`。集合必须非空且同型，其他运算符返回 `10003`。
- 结构约束：`groups` 1~2 组，组间 OR、组内 AND；每组 1~5 条条件；整条规则 ≤ 10 条；禁止空组、嵌套组、未知特征、类型错配。

---

## 2. 全局错误码总表

| HTTP | `code` | `message` | 触发场景 |
| --- | --- | --- | --- |
| 200 | `0` | `ok` | 成功（含幂等重放 `idempotent_replay: true`） |
| 200 | `10001` | 参数缺失或格式非法 | 必填缺失、`event_no` 超 32 位、编号非法字符、时间 / 金额 / IP / 手机号格式错、黑名单确认条目未覆盖全部候选、单据编号重复等 |
| 200 | `10002` | 枚举值非法 | `event_type`、`list_type`、`dimension`、`decision`、`conclusion`、`enabled` 等枚举不在合法集合 |
| 200 | `10003` | 规则 AST 或阈值不合法 | 组数 / 条数超限、未知特征、操作符不在白名单、值类型错配、分值越界、不满足 `0 < review < reject < 100` |
| 200 | `20001` | 同事件号请求内容不一致 | `event_no` 已存在且 `request_hash` 与首次不同 |
| 200 | `20002` | 涉事买家未注册 | `POST /api/events/ingest` 的 `buyer_no` 在 `buyers` 中不存在 |
| 200 | `20003` | 关联订单不存在 | `order_pay` / `after_sale_apply` 引用的 `order_no` 不存在 |
| 200 | `20004` | 名单已存在 | 单条新增名单时 `(dimension, value, list_type)` 已有生效中记录（`effective_status='active'`） |
| 200 | `20005` | 批量导入校验失败 | 批内重复、格式错误或库内已生效同键；`data.errors` 给出全部错误行号与原因，整批零入库 |
| 200 | `20006` | 规则编码已存在 | 新增规则 `rule_code` 冲突 |
| 200 | `30001` | 案件不存在 | 按 `case_no` 查无记录 |
| 200 | `30002` | 案件当前状态不允许该操作 | 非 `reviewing` 提交处置、非 `pending_review` 认领 / 释放、非 `resolved` 重开 / 归档等 |
| 200 | `30003` | 动作与案件来源 / 轮次不匹配 | 对 `system_auto_reject` 调 `dispose`、对 `system_review` 或第 1 轮调 `reverse`、来源或结论不满足重开条件 |
| 200 | `30004` | 黑名单确认批次不存在或已处理 | `confirm_batch_id` 不存在、非 `reverse` 行或 `blacklist_confirm_status != 'pending'` |
| 200 | `30005` | 存在待处理的黑名单确认 | 归档前置校验发现 `pending` 确认批次 |
| 200 | `30006` | 存在未完成的业务恢复 | 归档前置校验发现 `recovery_batches.finished_at IS NULL` |
| 200 | `30007` | 已归档案件不可操作 | 对 `archived` 案件执行重开 / 改判 / 黑名单确认 / 归档 |
| 200 | `30008` | 重开与认领 / 改判人不得相同 | 当前操作人等于 `risk_case.last_reopen_by`（认领或改判时校验） |
| 200 | `30009` | 名单当前状态不可编辑 | 对 `expired` 或 `removed` 名单执行编辑 / 再次移出 |
| 200 | `40001` | 案件轮次已变化，请刷新后重试 | 请求体 `round_no != risk_case.current_round` |
| 200 | `40002` | 案件已被其他审核员认领 | 并发认领抢锁失败，或非持有人提交处置 / 释放 |
| 200 | `40003` | 事件正在判定中，请稍后重试 | `event_no` 已存在且 `decision IS NULL`（判定中或崩溃遗留） |
| 200 | `40004` | 同轮次已提交不同处置内容 | 同 `(case_id, round_no, action_type)` 已有记录且语义（结论或加黑主体集合）不一致 |
| 200 | `40005` | 黑名单条目状态已变化，请刷新后重新确认 | 确认移出时目标 `list_entry` 已被移出、已过期或非黑名单 |
| 200 | `40006` | 规则或阈值版本冲突 | 编辑规则 / 修改阈值时乐观锁 `version` 不匹配（`data.latest_version`） |
| 401 | `30101` | 未登录或缺少令牌 | 未携带 `Authorization: Bearer` 头 |
| 401 | `30102` | 令牌失效或已过期 | JWT 签名无效、过期或 `token_version` 不匹配 |
| 401 | `30103` | 账号已停用 | `users.status != 'active'`（登录或请求鉴权时） |
| 401 | `30104` | 用户名或密码错误 | 登录凭证校验失败 |
| 403 | `30201` | 无权限访问该资源 | 当前账号角色不在接口允许列表内 |
| 404 | `30301` | 请求资源不存在 | 规则 / 名单 / 审计记录或路由不存在 |
| 500 | `50001` | 系统未捕获异常 | 服务内部未知错误 |
| 500 | `50002` | 数据库不可用 | 数据库连接失败或查询超时 |
| 500 | `50003` | 兜底事务写入失败 | T3 回滚后兜底记录仍写入失败 |

> 错误响应示例（`20004`）：

```json
{
  "code": 20004,
  "message": "名单已存在",
  "data": null,
  "request_id": "req_20261221174120_9f8e7d"
}
```

---

## 3. 认证接口（`API-01` ~ `API-03`）

### API-01 登录 `POST /api/auth/login`

- **允许角色**：公开（无需令牌）
- **用途 / 对应页面**：登录页（UI 4.1）；造数脚本以预置账号登录获取令牌
- **Path / Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `username` | string | 是 | 去首尾空白后按唯一索引大小写不敏感匹配 |
| `password` | string | 是 | 与 `users.password_hash` 做 bcrypt 校验，不在日志中出现 |

```json
{ "username": "reviewer_a", "password": "123456" }
```

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `token` | string | JWT Access Token（HS256，8 小时） |
| `token_type` | string | 固定 `"Bearer"` |
| `expires_in` | int | 28800（秒） |
| `user.user_id` / `user.username` / `user.display_name` / `user.role` | int / string / string / enum | 当前账号信息（不返回 `password_hash` / `token_version`） |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig",
    "token_type": "Bearer",
    "expires_in": 28800,
    "user": { "user_id": 1, "username": "reviewer_a", "display_name": "张审核", "role": "reviewer" }
  },
  "request_id": "req_20261221150001_a1b2c3"
}
```

- **错误码**：`10001`（缺用户名或密码）、`30104`（用户名或密码错）、`30103`（密码正确但账号已停用）、`50001`、`50002`
- **处理步骤**：① 校验必填；② 按 `username` 点查 `users`，不存在或 bcrypt 校验失败 → `30104`；③ `status != 'active'` → `30103`；④ 签发 JWT（载荷 `{sub: username, tv: token_version, iat, exp}`），返回令牌与用户信息。
- **并发 / 幂等**：只读 + 签发，无状态变更；多次登录各自签发独立令牌，旧令牌仍有效至过期或被递增 `token_version` 失效。

### API-02 登出 `POST /api/auth/logout`

- **允许角色**：任一已登录
- **用途 / 对应页面**：顶部栏「退出登录」
- **Path / Query 参数**：无
- **请求体**：无（`{}` 或空体）

- **响应 `data`**：`null`

```json
{ "code": 0, "message": "ok", "data": null, "request_id": "req_20261221150500_a1b2c3" }
```

- **错误码**：无特有业务码（仅通用码）
- **处理步骤**：① 鉴权；② `UPDATE users SET token_version = token_version + 1 WHERE id = 当前 user_id`（登出后该账号全部旧令牌失效）；③ 返回 `null`。
- **并发 / 幂等**：重复登出：第二次携带旧令牌将因 `tv` 不匹配返回 `30102`（等价于已失效）；不写审计（9 类不含登出）。

### API-03 当前用户信息 `GET /api/auth/me`

- **允许角色**：任一已登录
- **用途 / 对应页面**：前端路由守卫初始化当前用户与角色；顶部栏显示姓名
- **Path / Query 参数**：无；**请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `user_id` / `username` / `display_name` / `role` | int / string / string / enum | 当前登录账号 |
| `status` | enum | `active` / `disabled` |

```json
{
  "code": 0,
  "message": "ok",
  "data": { "user_id": 1, "username": "reviewer_a", "display_name": "张审核", "role": "reviewer", "status": "active" },
  "request_id": "req_20261221150600_a1b2c3"
}
```

- **错误码**：无特有业务码（仅通用码；令牌失效 `30102`）
- **处理步骤**：① 鉴权（校验签名、`status='active'`、`tv`）；② 返回库中最新 `role`。
- **并发 / 幂等**：纯只读。

---

## 4. 事件接入接口（`API-04`）

### API-04 接入风险事件 `POST /api/events/ingest`

- **允许角色**：任一已登录（造数脚本使用 `admin_a` 令牌；不向前端页面暴露）
- **用途 / 对应页面 / 脚本**：`scripts/simulate_events.py` 写入历史基准事件与全部演示事件；`scripts/eval_metrics.py` 不走本接口
- **Path / Query 参数**：无
- **请求体（公共字段）**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `event_no` | string | 是 | 调用方生成的事件编号，1～32 字符非空文本，保留原值并区分大小写（如 `EVT20261221000101`），全局唯一 |
| `event_type` | enum | 是 | `login` / `coupon_receive` / `order_create` / `order_pay` / `after_sale_apply` |
| `user_id` | string | 是 | **买家业务编号 `buyer_no`**（大写字母 / 数字 / 连字符，≤ 32 位），须已在 `buyers` 中存在 |
| `device_id` | string | 是 | **设备业务编号 `device_no`**（大写字母 / 数字 / 连字符，≤ 64 位） |
| `event_time` | string | 是 | 业务事件发生时间，北京时间 `YYYY-MM-DD HH:mm:ss` |
| `ip` | string | 是 | 合法 IPv4 点分十进制 |
| `simulate_fault` | enum \| null | 否 | `timeout` / `exception` / `null`；仅环境变量 `FAULT_INJECT_ENABLED=true` 时在 T2 生效，默认关闭时忽略；**不参与 `request_hash`** |

**专属字段（按 `event_type` 必填）**

| 事件类型 | 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- | --- |
| `login` | `login_channel` | enum | 是 | `app` / `mini_program` / `web` |
| `coupon_receive` | `coupon_record_no` | string | 是 | 领券记录编号（唯一，≤ 40 位） |
| | `coupon_code` | string | 是 | 优惠券批次编码（≤ 40 位） |
| | `coupon_name` | string | 否 | 优惠券名称（≤ 128 字） |
| | `face_value` | string | 是 | 券面额，金额字符串且 `> 0` 且最多两位小数 |
| | `expire_at` | string | 否 | 券到期时间，北京时间，须晚于 `event_time` |
| `order_create` | `order_no` | string | 是 | 订单编号（唯一，≤ 40 位） |
| | `product_name` | string | 否 | 商品名称（≤ 128 字） |
| | `category` | string | 是 | 商品品类（≤ 64 字） |
| | `amount` | string | 是 | 订单金额，`> 0` |
| | `shipping_address` | string | 是 | 收货地址（2~255 字） |
| | `shipping_phone` | string | 是 | 收货手机号，11 位数字 |
| `order_pay` | `order_no` | string | 是 | 关联订单编号，须已存在 |
| | `pay_amount` | string | 是 | 支付金额，`> 0` |
| | `pay_method` | enum | 是 | `alipay` / `wechat` / `bank_card` |
| `after_sale_apply` | `after_sale_no` | string | 是 | 售后申请编号（唯一，≤ 40 位） |
| | `order_no` | string | 是 | 关联原订单编号，须已存在 |
| | `refund_amount` | string | 是 | 申请退款金额，`> 0` |
| | `refund_reason` | enum | 是 | `not_received` / `damaged` / `quality_issue` / `other` |
| | `shipping_address` | string | 是 | 收货地址（2~255 字） |
| | `shipping_phone` | string | 是 | 收货手机号，11 位数字 |

> 券名、商品名、券到期时间均为可选补充信息。优先取请求值，再取模拟目录中的对应信息。仍缺名称时用券编码、商品品类作为展示名；无期限配置时，仅演示券按事件发生时刻加 30 天生成模拟到期时间，显式期限须晚于事件时间。以上为演示数据约定，不改变 PRD 必填集。补齐只用于写模拟单据，不回写原始请求，也不把补出的值加入幂等摘要。 未定义字段忽略。

**五类事件请求示例**

`login`：
```json
{
  "event_no": "EVT20261221000105",
  "event_type": "login",
  "user_id": "U20261201001",
  "device_id": "DEV-8A3F91C",
  "event_time": "2026-12-21 11:00:00",
  "ip": "10.10.1.5",
  "login_channel": "app"
}
```

`coupon_receive`：
```json
{
  "event_no": "EVT20261221000101",
  "event_type": "coupon_receive",
  "user_id": "U20261201001",
  "device_id": "DEV-8A3F91C",
  "event_time": "2026-12-21 10:15:30",
  "ip": "114.242.10.8",
  "coupon_record_no": "CPN202612210088",
  "coupon_code": "CAMP202612",
  "coupon_name": "年末满200减50",
  "face_value": "50.00",
  "expire_at": "2026-12-31 23:59:59",
  "simulate_fault": null
}
```

`order_create`：
```json
{
  "event_no": "EVT20261221000106",
  "event_type": "order_create",
  "user_id": "U20261201001",
  "device_id": "DEV-8A3F91C",
  "event_time": "2026-12-21 11:05:00",
  "ip": "10.10.1.5",
  "order_no": "ORD202612210001",
  "product_name": "数码相机",
  "category": "数码",
  "amount": "2500.00",
  "shipping_address": "北京市海淀区中关村大街 1 号",
  "shipping_phone": "13800001111"
}
```

`order_pay`：
```json
{
  "event_no": "EVT20261221000107",
  "event_type": "order_pay",
  "user_id": "U20261201001",
  "device_id": "DEV-8A3F91C",
  "event_time": "2026-12-21 11:06:00",
  "ip": "10.10.1.5",
  "order_no": "ORD202612210001",
  "pay_amount": "2500.00",
  "pay_method": "alipay"
}
```

`after_sale_apply`：
```json
{
  "event_no": "EVT20261221000108",
  "event_type": "after_sale_apply",
  "user_id": "U20261201001",
  "device_id": "DEV-8A3F91C",
  "event_time": "2026-12-21 11:10:00",
  "ip": "10.10.1.5",
  "after_sale_no": "AFS202612210012",
  "order_no": "ORD202612210001",
  "refund_amount": "2500.00",
  "refund_reason": "not_received",
  "shipping_address": "北京市海淀区中关村大街 1 号",
  "shipping_phone": "13800001111"
}
```

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `event_id` / `event_no` | int / string | 事件主键 / 事件编号 |
| `event_type` | enum | 原请求事件类型 |
| `event_time` | string | 业务发生时间，北京时间 YYYY-MM-DD HH:mm:ss |
| `biz_no` | string \| null | 订单、领券或售后单号，登录为空 |
| `buyer_id` / `buyer_no` | int / string | 买家主键 / 业务编号 |
| `device_id` / `device_no` | int / string | 设备主键 / 业务编号 |
| `decision` | enum | 首次判定结论 `pass` / `review` / `reject`（Fail-Closed 兜底为 `review`） |
| `current_decision` | enum | 当前有效结论（首次返回与 `decision` 一致） |
| `risk_score` | int \| null | 封顶后评分；降级放行（Fail-Open）与兜底转人审（Fail-Closed）为 `null` |
| `risk_level` | enum | 风险等级（Fail-Open 为 `low`，Fail-Closed 为 `medium`） |
| `case_created` | bool | 本次是否新建案件（`pass` 或合并入已有案件为 `false`） |
| `case_id` / `case_no` | int \| null / string \| null | 关联案件；`pass` 或无案件为 `null` |
| `degraded` | bool | 是否降级放行 |
| `fault_type` | enum | 正常为 `none`（库内 NULL），异常为 `timeout` 或 `exception` |
| `idempotent_replay` | bool | 是否命中事件号幂等返回首次结果 |

首次判定字段与 `case_created` 均取固化值，`current_decision` 反映查询时的当前结论。成功重放仅重读，不重新执行判定或单据操作。

**响应示例（首次处理，`reject` 独立建案）**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "event_id": 1001,
    "event_no": "EVT20261221000101",
    "event_type": "coupon_receive",
    "event_time": "2026-12-21 10:15:30",
    "biz_no": "CPN202612210088",
    "buyer_id": 12,
    "buyer_no": "U20261201001",
    "device_id": 5,
    "device_no": "DEV-8A3F91C",
    "decision": "reject",
    "current_decision": "reject",
    "risk_score": 100,
    "risk_level": "high",
    "case_created": true,
    "case_id": 88,
    "case_no": "CASE202612210001",
    "degraded": false,
    "fault_type": "none",
    "idempotent_replay": false
  },
  "request_id": "req_20261221101530_0001"
}
```

**响应示例（同号同内容重复提交，返回首次结果）**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "event_id": 1001,
    "event_no": "EVT20261221000101",
    "event_type": "coupon_receive",
    "event_time": "2026-12-21 10:15:30",
    "biz_no": "CPN202612210088",
    "buyer_id": 12,
    "buyer_no": "U20261201001",
    "device_id": 5,
    "device_no": "DEV-8A3F91C",
    "decision": "reject",
    "current_decision": "reject",
    "risk_score": 100,
    "risk_level": "high",
    "case_created": true,
    "case_id": 88,
    "case_no": "CASE202612210001",
    "degraded": false,
    "fault_type": "none",
    "idempotent_replay": true
  },
  "request_id": "req_20261221101542_0002"
}
```

**响应示例（`login` 超时 Fail-Open 降级放行）**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "event_id": 1005,
    "event_no": "EVT20261221000105",
    "event_type": "login",
    "event_time": "2026-12-21 11:00:00",
    "biz_no": null,
    "buyer_id": 12,
    "buyer_no": "U20261201001",
    "device_id": 5,
    "device_no": "DEV-8A3F91C",
    "decision": "pass",
    "current_decision": "pass",
    "risk_score": null,
    "risk_level": "low",
    "case_created": false,
    "case_id": null,
    "case_no": null,
    "degraded": true,
    "fault_type": "timeout",
    "idempotent_replay": false
  },
  "request_id": "req_20261221110020_0005"
}
```

**响应示例（`order_pay` 异常 Fail-Closed 兜底转人审）**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "event_id": 1007,
    "event_no": "EVT20261221000107",
    "event_type": "order_pay",
    "event_time": "2026-12-21 11:06:00",
    "biz_no": "ORD202612210001",
    "buyer_id": 12,
    "buyer_no": "U20261201001",
    "device_id": 5,
    "device_no": "DEV-8A3F91C",
    "decision": "review",
    "current_decision": "review",
    "risk_score": null,
    "risk_level": "medium",
    "case_created": true,
    "case_id": 90,
    "case_no": "CASE202612210002",
    "degraded": false,
    "fault_type": "exception",
    "idempotent_replay": false
  },
  "request_id": "req_20261221110610_0007"
}
```

- **错误码**：`10001`（字段缺失 / 格式非法 / 单据编号重复）、`10002`（事件类型或专属枚举非法）、`20001`（同事件号不同内容）、`20002`（买家未注册）、`20003`（关联订单不存在）、`40003`（同事件号判定中）、通用码
- **处理步骤**
  1. 鉴权（任意角色令牌；`simulate_fault` 仅 `FAULT_INJECT_ENABLED=true` 时生效）。
  2. 参数校验：公共字段 + 专属字段 + 枚举 / 金额 / 手机号 / IPv4 / 时间格式；非法返回 `10001` / `10002`，不受理、不计大盘、不建设备。
  3. 解析买家：按 `buyer_no` 查 `buyers`，不存在返回 `20002`。
  4. 校验关联单据：`order_pay` / `after_sale_apply` 的 `order_no` 不在 `orders` 返回 `20003`。
  5. **T1 事务（独立短事务，REPEATABLE READ）**，顺序固定：
     1. 解析或补建设备：按 `device_no` 查 `devices`；不存在则本事务内补建（`first_seen_at = last_seen_at = event_time`，并发以 `uk_device_no` 兜底重查）；已存在且 `event_time > last_seen_at` 时更新 `last_seen_at`。
     2. 按 module-design §2.6 计算 `request_hash`（不含 `simulate_fault`）。
     3. 插入 `risk_event`（区 2 证据列 `NULL`、`current_decision = NULL`、`biz_status = 'normal'`、`degraded = 0`）。遇 `uk_event_no` 冲突（1062）：**回滚本事务**（设备补建一并回滚），回查已存在行（不覆盖）：① `request_hash` 相同且 `decision IS NOT NULL` → 按该行组装首次结果响应并置 `idempotent_replay = true`（若 `case_id` 非空查 `case_no` 一并返回）；② `request_hash` 不同 → `20001`；③ `decision IS NULL` → `40003`。
     4. 写入初始业务单据：`order_create` → `orders`（`status='created'`, `pay_status='unpaid'`）；`coupon_receive` → `coupon_records`（`status='valid'`）；`after_sale_apply` → `after_sales`（`status='pending_process'`, 解析 `order_id`）；`login` 与 `order_pay` 不新建单据。单据编号唯一键冲突 → 回滚并返回 `10001`。
     5. 提交 T1。
  6. **T2 事务（判定写入，REPEATABLE READ）**：
     1. 特征聚合（14 项，**包含本事件**，**不按 `decision` 过滤**；注册 IP 查 `buyers.reg_ip`）；
     2. 名单判定（黑优先 `reject` 100 分短路 > 无黑中白 `pass` 0 分短路 > 灰 +30 后继续累加）与规则求值（`enabled=1 AND event_type IN ('all', 本次类型)` 规则按 `score DESC, id ASC` 稳定遍历，封顶 100，按 `threshold_config` 映射 `pass` / `review` / `reject`），复用 `domain/evaluator.py` 纯函数；查询前后和求值结束统一检查 3000 ms 截止时间，到限回滚 T2 进入 T3，不得先行建案；
     3. 一次性回填区 2 固化证据列（`feature_snapshot` / `list_basis` / `hit_detail` / `rule_version_ids` / `thresholds` / `decision` / `risk_score` / `rule_score_raw` / `risk_level` / `degraded=0` / `fault_type=NULL` / `judge_ms` / `judged_at`）并置 `current_decision = decision`、`biz_status`（`pass`→`normal`，`review`→`suspended`，`reject`→`blocked`）、`biz_updated_at`；逐条命中写入 `event_hits`；
     4. 建案 / 合并（仅 `review` / `reject`）：先对 `buyers` 行加锁（`SELECT id FROM buyers WHERE id=%s FOR UPDATE`）串行化同买家建案；`reject` → 新建 `risk_case`（`source='system_auto_reject'`, `status='resolved'`, `original_conclusion = final_conclusion = 'auto_reject'`, `risk_level='high'`, `event_count=1`, `closed_at=NOW()`）；`review` → 查候选 `(buyer_id, event_type, source='system_review', status IN ('pending_review','reviewing'), first_event_time <= t < first_event_time + INTERVAL 1 HOUR)`，`ORDER BY first_event_time DESC, id ASC LIMIT 1 FOR UPDATE`；命中 → 合并（保留认领人、`risk_level` 取最高、`risk_score` 取最新、`event_count+1`、`last_event_time` 更新）；未命中 → 新建 `risk_case`（`pending_review`, `system_review`）；回填 `risk_event.case_id` 并固化 `case_created`（仅新建为 1，无案或合并为 0）；
     5. 业务联动（按 module-design §5.3）：`login` 仅放行时追加 `login_history`（`source_event_id` 唯一防重）；`order_create` / `order_pay` 仅当 `orders.status='created'` 时按结论切换（`suspended` / `cancelled_by_risk` / `paid_shipping + paid`，首次切入风险态写 `pre_risk_status='created'`）；券 / 售后按结论与挂起规则更新状态；
     6. 提交 T2，按响应字段返回。
  7. **T3 事务（仅 T2 超时 / 异常 / 注入故障时）**：T2 回滚后独立短事务：锁原事件行（`SELECT ... FOR UPDATE WHERE id=%s`），确认 `decision IS NULL` 后写入兜底结果：Fail-Open（`login` / `coupon_receive` / `order_create`）→ `decision='pass'`, `degraded=1`, `fault_type='timeout'|'exception'`, `risk_score=NULL`, `risk_level='low'`, `current_decision='pass'`, `biz_status='normal'`，不建案，`login` 仍追加 `login_history`；Fail-Closed（`order_pay` / `after_sale_apply`）→ `decision='review'`, `degraded=0`, `fault_type`, `risk_score=NULL`, `risk_level='medium'`, `current_decision='review'`, `biz_status='suspended'`，按 T2 同规则新建 / 合并 `system_review` 案件（`risk_score=0`）并挂起业务（`orders.status='suspended'` 且记 `pre_risk_status` / `after_sales.status='suspended'`）；同样固化 `case_created`，提交 T3 后返回。
- **并发 / 幂等**：`event_no` 唯一索引兜底幂等；T1 冲突分支不覆盖已存在行；T2 判定预算 3000 ms（单调时钟 + `MAX_EXECUTION_TIME` + `read_timeout=1s`）；数据库整体不可用时无法写 T3 → HTTP 500 + `50002` / `50003`，禁止返回已放行或已挂起。

---

## 5. 审核工作台接口（`API-05` ~ `API-14`）

### API-05 案件列表 `GET /api/cases`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：工作台左栏快捷视图、组合筛选、分页与各状态计数（UI 4.3）
- **Query 参数**

| 参数 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `quick_view` | enum | 否 | `pending`（待审）/ `my_reviewing`（我审核中）/ `resolved_auto_reject`（已处置·自动拦截）/ `all`（全部含已归档）；与 `status` 同传时以 `quick_view` 为准 |
| `status` | string | 否 | 逗号分隔的枚举集合 `pending_review,reviewing,resolved,archived`；默认 `pending_review,reviewing,resolved`（排除已归档） |
| `source` | enum | 否 | `system_auto_reject` / `system_review` |
| `risk_level` | enum | 否 | `low` / `medium` / `high` |
| `event_type` | enum | 否 | 五类之一 |
| `keyword` | string | 否 | 模糊匹配 `case_no` 或 `buyer_no`（≤ 32 位） |
| `trigger_time_start` / `trigger_time_end` | string | 否 | 触发时间范围（按 `last_event_time`），`YYYY-MM-DD HH:mm:ss`；起 ≤ 止 |
| `page` / `page_size` | int | 否 | 默认 1 / 20，`page_size` ≤ 100 |

- **请求体**：无
- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `list` | array | `CaseListItem[]`（定义见 §1.5） |
| `total` / `page` / `page_size` | int | 分页信息 |
| `counts` | object | 除 `status` / `quick_view` 外其余筛选条件下的各状态计数：`{ pending_review, reviewing, resolved, archived, all }` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      {
        "case_id": 88,
        "case_no": "CASE202612210001",
        "buyer_id": 12,
        "buyer_no": "U20261201001",
        "event_type": "coupon_receive",
        "source": "system_auto_reject",
        "status": "resolved",
        "current_round": 1,
        "risk_level": "high",
        "risk_score": 100,
        "event_count": 1,
        "first_event_time": "2026-12-21 10:15:30",
        "last_event_time": "2026-12-21 10:15:30",
        "claimed_by": null,
        "claimed_by_name": null,
        "original_conclusion": "auto_reject",
        "final_conclusion": "auto_reject"
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20,
    "counts": { "pending_review": 5, "reviewing": 1, "resolved": 32, "archived": 4, "all": 42 }
  },
  "request_id": "req_20261221160001_a1b2c3"
}
```

- **错误码**：`10001`（分页 / 时间范围参数非法）、`10002`（枚举非法）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 解析快捷视图与筛选（默认排除已归档）；③ 查询 `risk_case`（`idx_case_status_created`、`idx_case_merge` 等索引），`ORDER BY created_at DESC, id DESC` 分页；④ 另查 `counts`；⑤ 返回。**只读，无事务写入**。
- **并发 / 幂等**：仅读。`my_reviewing` 以 `claimed_by = 当前 user_id AND status='reviewing'` 过滤。

### API-06 案件详情聚合 `GET /api/cases/{case_no}`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：工作台中栏（画像、全部事件与逐事件证据、一跳图谱）与右栏（判定摘要、恢复结果卡片、待确认黑名单批次、操作区）（UI 4.3）
- **Path 参数**：`case_no`（string，案件编号）。**Query 参数**：无。**请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case` | object | 案件基础信息：`case_id`, `case_no`, `buyer_id`, `buyer_no`, `event_type`, `source`, `status`, `current_round`, `risk_level`, `risk_score`, `event_count`, `first_event_time`, `last_event_time`, `claimed_by`, `claimed_by_name`, `claimed_at`, `original_conclusion`, `final_conclusion`, `closed_at`, `last_reopen_by`, `last_reopen_by_name`, `last_reopen_reason`, `last_reopened_at`, `archived_at`, `archived_by_name` |
| `summary` | object | 右栏判定摘要：`original_risk_score`、`original_risk_level`（取案内最早一条事件的固化值）、`original_conclusion`、`final_conclusion`、`current_risk_score`、`current_risk_level`、`last_reopen_by_name`、`last_reopen_reason`、`is_reopened`（`current_round > 1`）、`snapshot_rule_version`（最早事件规则快照中的最大 `version`）、`snapshot_review_threshold`、`snapshot_reject_threshold`（取最早事件证据）、`current_rule_version`（当前生效 `risk_rule.version` 最大值）、`current_review_threshold`、`current_reject_threshold`（供前端计算差异警示条） |
| `user_profile` | object | 涉事买家画像：`buyer_id`, `buyer_no`, `account_name`, `phone_masked`（脱敏）, `phone`（完整手机号，仅本接口返回）, `reg_time`, `reg_ip`, `register_device_id`, `register_device_no`, `risk_tags`（string[]，如「新注册账号」「设备聚集」「地址高频退款」「黑名单」）, `recent_event_cnt_1h`, `recent_reject_cnt_1h` |
| `events` | array | 案下全部事件（`EventItem[]`，按 `event_time ASC, id ASC`），含逐事件证据、规则快照与单据摘要（定义见 §1.5） |
| `graph` | object | `GraphView`（一跳关联实体图谱，上限 20 节点，含 `truncated`） |
| `recovery_batch` | object \| null | 最近一次改判放行的恢复批次 `RecoveryBatchView`；无则 `null`（改判放行后与归档后均可查） |
| `pending_blacklist_confirm` | object \| null | 存在 `pending` 黑名单确认批次时返回 `BlacklistConfirmView`，否则 `null` |
| `actions` | array | 历次案件动作（`case_actions`，按时间升序）：`[{ id, round_no, action_type, conclusion, reason, user_id, username, blacklist_confirm_status, blacklist_confirmed_at, created_at }]` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "case": {
      "case_id": 88,
      "case_no": "CASE202612210001",
      "buyer_id": 12,
      "buyer_no": "U20261201001",
      "event_type": "coupon_receive",
      "source": "system_auto_reject",
      "status": "resolved",
      "current_round": 2,
      "risk_level": "high",
      "risk_score": 100,
      "event_count": 1,
      "first_event_time": "2026-12-21 10:15:30",
      "last_event_time": "2026-12-21 10:15:30",
      "claimed_by": null,
      "claimed_by_name": null,
      "claimed_at": null,
      "original_conclusion": "auto_reject",
      "final_conclusion": "manual_pass",
      "closed_at": "2026-12-21 14:10:00",
      "last_reopen_by": 2,
      "last_reopen_by_name": "李复核",
      "last_reopen_reason": "买家申诉提供凭证",
      "last_reopened_at": "2026-12-21 14:00:00",
      "archived_at": null,
      "archived_by_name": null
    },
    "summary": {
      "original_risk_score": 100,
      "original_risk_level": "high",
      "original_conclusion": "auto_reject",
      "final_conclusion": "manual_pass",
      "current_risk_score": 100,
      "current_risk_level": "high",
      "last_reopen_by_name": "李复核",
      "last_reopen_reason": "买家申诉提供凭证",
      "is_reopened": true,
      "snapshot_rule_version": 3,
      "snapshot_review_threshold": 60,
      "snapshot_reject_threshold": 80,
      "current_rule_version": 3,
      "current_review_threshold": 60,
      "current_reject_threshold": 80
    },
    "user_profile": {
      "buyer_id": 12,
      "buyer_no": "U20261201001",
      "account_name": "buyer_001",
      "phone_masked": "138****1111",
      "phone": "13800001111",
      "reg_time": "2026-12-21 09:00:00",
      "reg_ip": "10.10.1.5",
      "register_device_id": 5,
      "register_device_no": "DEV-8A3F91C",
      "risk_tags": ["新注册账号", "设备聚集"],
      "recent_event_cnt_1h": 2,
      "recent_reject_cnt_1h": 1
    },
    "events": [
      {
        "event_id": 1001,
        "event_no": "EVT20261221000101",
        "event_type": "coupon_receive",
        "event_time": "2026-12-21 10:15:30",
        "device_id": 5,
        "device_no": "DEV-8A3F91C",
        "ip": "114.242.10.8",
        "biz_no": "CPN202612210088",
        "subject_amount": "50.00",
        "decision": "reject",
        "current_decision": "pass",
        "risk_score": 100,
        "risk_level": "high",
        "degraded": false,
        "fault_type": null,
        "biz_status": "released",
        "biz_updated_at": "2026-12-21 14:10:00",
        "judged_at": "2026-12-21 10:15:30",
        "judge_ms": 86,
        "feature_snapshot": {
          "user_reg_age_hours": 2,
          "same_device_reg_users_24h": 3,
          "same_ip_reg_users_24h": 3,
          "same_device_coupon_cnt_1h": 3,
          "same_ip_coupon_cnt_1h": 3,
          "same_user_coupon_cnt_1h": 3,
          "same_device_order_cnt_1h": 0,
          "same_user_unpaid_order_cnt_24h": 0,
          "same_user_login_ip_city_diff": false,
          "same_user_order_pay_cnt_1h": 0,
          "same_address_refund_users_30d": 0,
          "same_phone_refund_rate_24h": 0,
          "same_user_high_value_refund_cnt_7d": 0,
          "is_proxy_or_idc_ip": true
        },
        "list_basis": { "black": [], "white": [], "grey": [], "grey_score": 0, "short_circuit": null },
        "hit_rules": [
          {
            "rule_id": 1,
            "rule_code": "R-NET-001",
            "rule_name": "新账号使用代理或机房网络",
            "rule_version_id": 1,
            "version": 1,
            "score": 30,
            "matched_groups": [
              {
                "group_no": 1,
                "conditions": [
                  { "feature": "user_reg_age_hours", "actual_value": 2, "op": "<", "compare_value": 24 },
                  { "feature": "is_proxy_or_idc_ip", "actual_value": true, "op": "==", "compare_value": true }
                ]
              }
            ]
          }
        ],
        "rule_version_ids": [1, 2, 3],
        "rule_snapshot": [
          {
            "rule_version_id": 1,
            "rule_id": 1,
            "rule_code": "R-NET-001",
            "rule_name": "新账号使用代理或机房网络",
            "version": 1,
            "score": 30,
            "enabled": true,
            "conditions": {
              "groups": [
                {
                  "logic": "AND",
                  "conditions": [
                    { "feature": "user_reg_age_hours", "op": "<", "value": 24 },
                    { "feature": "is_proxy_or_idc_ip", "op": "==", "value": true }
                  ]
                }
              ]
            }
          }
        ],
        "thresholds": { "review": 60, "reject": 80 },
        "biz_doc": {
          "biz_type": "coupon",
          "biz_no": "CPN202612210088",
          "status": "valid",
          "amount": "50.00",
          "pay_status": null,
          "expire_at": "2026-12-31 23:59:59",
          "order_no": null
        }
      }
    ],
    "graph": {
      "center": { "node_id": "buyer:U20261201001", "node_type": "buyer", "label": "U20261201001" },
      "nodes": [
        { "node_id": "buyer:U20261201001", "node_type": "buyer", "value": "U20261201001", "label": "U20261201001", "relation_types": [], "event_count": 2, "last_related_at": "2026-12-21 10:15:30", "is_center": true },
        { "node_id": "device:DEV-8A3F91C", "node_type": "device", "value": "DEV-8A3F91C", "label": "DEV-8A3F91C", "relation_types": ["same_device"], "event_count": 5, "last_related_at": "2026-12-21 10:15:30", "is_center": false },
        { "node_id": "ip:114.242.10.8", "node_type": "ip", "value": "114.242.10.8", "label": "114.242.10.8", "relation_types": ["same_ip"], "event_count": 4, "last_related_at": "2026-12-21 10:15:30", "is_center": false }
      ],
      "edges": [
        { "source": "buyer:U20261201001", "target": "device:DEV-8A3F91C", "relation_type": "same_device", "event_count": 2 },
        { "source": "buyer:U20261201001", "target": "ip:114.242.10.8", "relation_type": "same_ip", "event_count": 2 }
      ],
      "truncated": false,
      "total_nodes": 3
    },
    "recovery_batch": {
      "batch_id": 5,
      "batch_no": "REC202612210001",
      "case_action_id": 17,
      "status": "success",
      "overall_result": "success",
      "finished_at": "2026-12-21 14:10:02",
      "total_count": 1,
      "recovered_count": 1,
      "not_required_count": 0,
      "failed_count": 0,
      "initiated_by": 2,
      "initiated_by_name": "李复核",
      "created_at": "2026-12-21 14:10:01",
      "items": [
        { "item_id": 9, "object_type": "coupon", "object_no": "CPN202612210088", "event_id": 1001, "event_no": "EVT20261221000101", "result": "recovered", "reason": null, "processed_at": "2026-12-21 14:10:02" }
      ]
    },
    "pending_blacklist_confirm": {
      "confirm_batch_id": 17,
      "blacklist_confirm_status": "pending",
      "blacklist_confirmed_at": null,
      "blacklist_confirmed_by": null,
      "blacklist_confirmed_by_name": null,
      "items": [
        { "list_entry_id": 2, "dimension": "ip", "value": "198.51.100.88", "list_type": "black", "reason": "初始化黑白冲突样本（黑名单优先拦截）", "expire_at": null, "created_by": 3, "created_by_name": "王策略", "created_at": "2026-12-21 09:00:00", "decision": null }
      ]
    },
    "actions": [
      { "id": 16, "round_no": 2, "action_type": "reopen", "conclusion": null, "reason": "买家申诉提供凭证", "user_id": 2, "username": "reviewer_b", "blacklist_confirm_status": "not_required", "blacklist_confirmed_at": null, "created_at": "2026-12-21 14:00:00" },
      { "id": 17, "round_no": 2, "action_type": "reverse", "conclusion": "manual_pass", "reason": "核实为共享 Wi-Fi 误杀", "user_id": 2, "username": "reviewer_b", "blacklist_confirm_status": "pending", "blacklist_confirmed_at": null, "created_at": "2026-12-21 14:10:01" }
    ]
  },
  "request_id": "req_20261221161200_a1b2c3"
}
```

- **错误码**：`30001`（案件不存在）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 按 `case_no` 查 `risk_case`（不存在 `30001`）；③ 一次只读视图批量取：`risk_event`（按 `case_id`，`event_time ASC, id ASC`）与 `event_hits` / `rule_version`（构建 `hit_rules`、`rule_snapshot`）、业务单据当前状态（`orders` / `coupon_records` / `after_sales`）、`buyers` + `devices`、图谱一跳关联（同注册或操作设备 / 同注册或操作 IP / 同地址 / 同手机号，按买家维度查询 `risk_event` / `buyers` / `devices`，仅 1 跳，上限 20 节点并截取）、`recovery_batches` + `recovery_items`、`case_actions`、`pending` 的 `blacklist_confirm_result` 快照、画像的 `recent_event_cnt_1h` / `recent_reject_cnt_1h`（近 1 小时 `risk_event` 按 `event_time` 统计，`decision IS NOT NULL` 且 `decision='reject'` 计数）；④ 组装返回。**只读，不开写事务**；不加锁。
- **并发 / 幂等**：只读可重复调用；查询次数不随事件逐条增长（批量加载）。

### API-07 案件审计轨迹 `GET /api/cases/{case_no}/audit-trail`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：案件详情抽屉「查看案件审计轨迹」（UI 4.3）
- **Path 参数**：`case_no`。**Query 参数**：可选 `page` / `page_size`，默认 1 / 20。**请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `list` | array | `AuditLogItem[]`（§1.5，含摘要不含大快照），按 `created_at DESC, id DESC` 倒序；条件 `object_type='case' AND object_id=case_no` |
| `total` / `page` / `page_size` | int | 分页 |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      { "audit_id": 120, "chain_seq": 120, "action_type": "reverse", "user_id": 2, "username": "reviewer_b", "object_type": "case", "object_id": "CASE202612210001", "summary": "自动拦截 → 人工改判放行", "reason": "核实为共享 Wi-Fi 误杀", "request_id": "req_20261221141000_0002", "created_at": "2026-12-21 14:10:01" }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221161300_a1b2c3"
}
```

- **错误码**：`30001`（案件不存在）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 确认案件存在；③ 查 `audit_log`（`idx_object_created_id`），按 `created_at ASC, id ASC` 排序后分页，返回总数。
- **并发 / 幂等**：只读。

### API-08 开始审核（认领）`POST /api/cases/{case_no}/claim`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：右栏「开始审核」按钮（UI 4.3）；点开详情只读不占锁，点击本操作才锁定
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `round_no` | int | 是 | 必须等于 `risk_case.current_round` |

```json
{ "round_no": 1 }
```

- **响应 `data`**：`{ case_id, case_no, status: "reviewing", current_round, claimed_by, claimed_by_name, claimed_at }`

```json
{
  "code": 0,
  "message": "ok",
  "data": { "case_id": 101, "case_no": "CASE202612210002", "status": "reviewing", "current_round": 1, "claimed_by": 1, "claimed_by_name": "张审核", "claimed_at": "2026-12-21 10:20:00" },
  "request_id": "req_20261221102000_a1b2c3"
}
```

- **错误码**：`10001`、`30001`、`30002`（状态非 `pending_review`）、`30008`（重开案件操作人 = `last_reopen_by`）、`40001`、`40002`（并发被抢）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 按 `case_no` 查案件，不存在 `30001`；③ 校验 `round_no = current_round`，否则 `40001`；④ 若 `last_reopen_by = 当前 user_id` → `30008`（「重开案件需由其他审核员复核」）；⑤ 条件更新：`UPDATE risk_case SET status='reviewing', claimed_by=?, claimed_at=NOW() WHERE case_no=? AND status='pending_review' AND current_round=?`，影响行数 0 → 按当前状态返回 `30002`（或已被认领返回 `40002`）；⑥ 提交，返回锁信息。**单事务**，认领后立即提交，不长时间持锁。
- **并发 / 幂等**：依赖条件更新保证仅一人成功；重复认领（已是本人 `reviewing`）返回 `30002`（可提示已在审核中）；不写 `case_actions`（仅更新锁字段，C-07）。

### API-09 释放回待审 `POST /api/cases/{case_no}/release`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：右栏「释放回待审」按钮（UI 4.3；仅 `reviewing` 且持有人为自己时可见）
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `round_no` | int | 是 | 必须等于 `current_round` |
| `release_reason` | string | 否 | 选填（≤ 200 字）；仅记入运行日志，不落库（`risk_case` 无对应列） |

```json
{ "round_no": 1, "release_reason": "临时有事，先退回队列" }
```

- **响应 `data`**：`{ case_id, case_no, status: "pending_review", current_round, claimed_by: null, claimed_at: null }`

```json
{
  "code": 0,
  "message": "ok",
  "data": { "case_id": 101, "case_no": "CASE202612210002", "status": "pending_review", "current_round": 1, "claimed_by": null, "claimed_at": null },
  "request_id": "req_20261221102500_a1b2c3"
}
```

- **错误码**：`10001`、`30001`、`30002`（状态非 `reviewing`）、`40001`、`40002`（非当前持有人）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 查案件（`30001`）；③ 校验 `round_no`（`40001`）；④ 校验 `status='reviewing'`（`30002`）且 `claimed_by = 当前 user_id`（否则 `40002`）；⑤ 更新 `risk_case` 清空 `claimed_by` / `claimed_at`、`status='pending_review'`；⑥ 提交返回。不写 `case_actions`。
- **并发 / 幂等**：锁案件行（`FOR UPDATE`）后校验再更新；重复释放 → `30002`。

### API-10 常规人工处置 `POST /api/cases/{case_no}/dispose`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：右栏常规案处置表单「放行 / 拦截 / 拦截并拉黑」（UI 4.3）
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `round_no` | int | 是 | 必须等于 `current_round`（本接口仅第 1 轮 `system_review` 案件） |
| `conclusion` | enum | 是 | `manual_pass` / `manual_reject` / `manual_reject_blacklist` |
| `reason` | string | 是 | 处置原因，2~200 字（不参与幂等语义比对） |
| `blacklist_targets` | array | 条件必填 | 仅 `manual_reject_blacklist` 必填且非空（≤ 20 项）；每项 `{ "dimension": "user\|phone\|ip\|device\|address", "value": string }`；主体须为主账号或案件一跳可见实体（后端复核归属）；同一主体去重 |

```json
{
  "round_no": 1,
  "conclusion": "manual_reject_blacklist",
  "reason": "确认为团伙刷单设备，拦截并拉黑",
  "blacklist_targets": [
    { "dimension": "user", "value": "U20261201001" },
    { "dimension": "device", "value": "DEV-M01" }
  ]
}
```

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case_id` / `case_no` | int / string | 案件 |
| `status` | enum | 固定 `resolved` |
| `current_round` | int | 轮次 |
| `original_conclusion` / `final_conclusion` | enum | 原结论（首次处置时写入）/ 当前最终结论 |
| `closed_at` | string | 处置完成时间 |
| `idempotent_replay` | bool | 是否命中同轮幂等返回 |
| `biz_restore` | array \| null | 仅 `manual_pass` 返回：`[{ object_type, object_no, result: "recovered"\|"not_required"\|"failed", reason }]`；拦截类为 `null` |
| `blacklist` | object \| null | 仅 `manual_reject_blacklist` 返回：`{ added: [{ id, dimension, value, list_type: "black" }], reactivated: [{ id, dimension, value, list_type: "black" }], skipped_already_active: [{ dimension, value }] }` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "case_id": 101,
    "case_no": "CASE202612210002",
    "status": "resolved",
    "current_round": 1,
    "original_conclusion": "manual_reject_blacklist",
    "final_conclusion": "manual_reject_blacklist",
    "closed_at": "2026-12-21 10:40:00",
    "idempotent_replay": false,
    "biz_restore": null,
    "blacklist": {
      "added": [{ "id": 31, "dimension": "device", "value": "DEV-M01", "list_type": "black" }],
      "reactivated": [],
      "skipped_already_active": [{ "dimension": "user", "value": "U20261201001" }]
    }
  },
  "request_id": "req_20261221104000_a1b2c3"
}
```

- **错误码**：`10001`（参数 / 主体归属 / 原因长度非法）、`10002`、`30001`、`30002`（状态非 `reviewing`）、`30003`（来源非 `system_review` 或 `round_no != 1`）、`40001`、`40002`（非持有人）、`40004`（同轮语义不一致）、通用码
- **处理步骤**：
  1. 鉴权 + 角色校验；查案件（`30001`）；`round_no = current_round`（`40001`）。
  2. 按 `(case_id, round_no, 'manual_dispose')` 查 `case_actions`：
     - 存在且语义一致（`conclusion` 相同 + `blacklist_targets` 按 `dimension + value` 无序集合相同，`reason` 不参与）→ 返回首次结果并置 `idempotent_replay: true`；
     - 存在但语义不同 → `40004`。
  3. 首次提交校验：`source='system_review'` 且 `round_no = 1`（否则 `30003`）；`status='reviewing'` 且 `claimed_by = 当前 user_id`（否则 `30002` / `40002`）；`manual_reject_blacklist` 时 `blacklist_targets` 非空且存在主账号 / 一跳实体中（否则 `10001`）。
  4. **单事务**（锁序：`risk_case` → `risk_event` → 业务主表 → `list_entry` → `case_actions` → `audit_head`）：
     1. 更新 `risk_case`：`status='resolved'`、`original_conclusion = final_conclusion = conclusion`、`closed_at = NOW()`、`updated_at`；
     2. 对该案全部事件：`current_decision = ('manual_pass' ? 'pass' : 'reject')`、`biz_status`（放行 → `released`，拦截 → `blocked`）、`biz_updated_at = NOW()`；
     3. 业务联动：放行 → 订单 / 券 / 售后恢复原状态（`pre_risk_status` 或固定目标 `valid` / `pending_process`，按 PRD 8.8 三分类判定并返回 `biz_restore`；`login` 追加 `login_history`）；拦截类 → 锁定并取消本案挂起的未支付订单（suspended → cancelled_by_risk），保留原态并核查零更新结果（`cancelled_by_risk`）/ 冻结或作废券（`invalid_by_risk`）/ 驳回售后（`rejected_by_risk`）/ 登录 `blocked`；
     4. `blacklist_targets` 逐项按 `(dimension, value, list_type='black')` 行锁查询：无 → 新增；已生效 → 跳过并记 `skipped_already_active`；已失效 / 已移出 → 就地重激活（`status='active'`、新 `reason`、`expire_at` 未填为 `NULL`、`created_by`、`created_at`、清 `removed_*`）；
     5. 写 `case_actions`（`manual_dispose`；`blacklist_targets` 快照入 `blacklist_targets` 列；`before_state` / `after_state`）；
     6. 写 `manual_dispose` 审计（`object_type='case'`, `object_id=case_no`，含 `after_json` 中重激活 / 跳过明细）；
     7. 提交。
  5. 返回。
- **并发 / 幂等**：同轮同语义幂等返回首次结果；同轮异语义 `40004`；并发提交由 `uk_case_round_action` 与案件行锁兜底。

### API-11 重开复核 `POST /api/cases/{case_no}/reopen`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：右栏「重开复核」（UI 4.3；仅 `resolved` + `system_auto_reject` + 最终结论仍拦截 + 未归档可见）
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `round_no` | int | 是 | 必须等于 `current_round` |
| `reason` | string | 是 | 重开原因，2~255 字 |

```json
{ "round_no": 1, "reason": "买家申诉，补充凭证需复核" }
```

- **响应 `data`**：`{ case_id, case_no, status: "pending_review", current_round, last_reopen_by, last_reopen_by_name, last_reopen_reason, last_reopened_at }`

```json
{
  "code": 0,
  "message": "ok",
  "data": { "case_id": 88, "case_no": "CASE202612210001", "status": "pending_review", "current_round": 2, "last_reopen_by": 2, "last_reopen_by_name": "李复核", "last_reopen_reason": "买家申诉，补充凭证需复核", "last_reopened_at": "2026-12-21 14:00:00" },
  "request_id": "req_20261221140000_a1b2c3"
}
```

- **错误码**：`10001`、`30001`、`30002`（状态非 `resolved`）、`30003`（来源非 `system_auto_reject` 或最终结论已为放行）、`30007`（已归档）、`40001`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 锁案件行（`FOR UPDATE`）后查（不存在 `30001`）；③ `round_no = current_round`（`40001`）；④ 状态 `archived` → `30007`；非 `resolved` → `30002`；来源非 `system_auto_reject` 或 `final_conclusion = 'manual_pass'` → `30003`；⑤ 同一事务：`current_round = current_round + 1`、`status='pending_review'`、`last_reopen_by = 当前 user_id`、`last_reopen_reason = reason`、`last_reopened_at = NOW()`、清空 `claimed_by` / `claimed_at`；写 `case_actions`（`round_no = 新轮次`，`action_type='reopen'`，`reason`，前后状态）；写 `reopen` 审计；提交。原 `original_conclusion` 永久保留不变。
- **并发 / 幂等**：案件行锁 + 状态校验；成功后 `current_round` 已递增，旧页面再提交同请求将因 `round_no` 不匹配返回 `40001`；无独立重放分支。

### API-12 改判与恢复续办 `POST /api/cases/{case_no}/reverse`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：重开案复核表单「改判为放行 / 维持拦截」（UI 4.3）；改判放行后自动弹出黑名单处理确认弹窗并展示恢复结果卡片；中断时重调本接口续办
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `round_no` | int | 是 | 必须等于 `current_round`（本接口仅 `source='system_auto_reject'` 且 `round_no >= 2`） |
| `conclusion` | enum | 是 | `manual_pass`（改判为放行）/ `manual_reject`（维持拦截） |
| `reason` | string | 是 | 改判原因，2~200 字（不参与幂等语义比对） |

```json
{ "round_no": 2, "conclusion": "manual_pass", "reason": "核实为共享 Wi-Fi 误杀" }
```

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case_id` / `case_no` | int / string | 案件 |
| `status` | enum | 固定 `resolved` |
| `current_round` | int | 轮次 |
| `original_conclusion` / `final_conclusion` | enum | 原结论 / 改判后最终结论 |
| `closed_at` | string | 本轮处置完成时间 |
| `idempotent_replay` | bool | 是否同轮幂等返回（含续办完成后返回） |
| `recovery_batch` | object \| null | `RecoveryBatchView`；仅 `manual_pass` 返回（逐项短事务全部收尾后组装；中断回放时可能为 `in_progress`，重试即续办） |
| `blacklist_confirm` | object \| null | `BlacklistConfirmView`；仅 `manual_pass` 返回（候选 0 条时 `blacklist_confirm_status='not_required'`、`items=[]`） |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "case_id": 88,
    "case_no": "CASE202612210001",
    "status": "resolved",
    "current_round": 2,
    "original_conclusion": "auto_reject",
    "final_conclusion": "manual_pass",
    "closed_at": "2026-12-21 14:10:01",
    "idempotent_replay": false,
    "recovery_batch": {
      "batch_id": 5,
      "batch_no": "REC202612210001",
      "case_action_id": 17,
      "status": "success",
      "overall_result": "success",
      "finished_at": "2026-12-21 14:10:02",
      "total_count": 1,
      "recovered_count": 1,
      "not_required_count": 0,
      "failed_count": 0,
      "initiated_by": 2,
      "initiated_by_name": "李复核",
      "created_at": "2026-12-21 14:10:01",
      "items": [
        { "item_id": 9, "object_type": "coupon", "object_no": "CPN202612210088", "event_id": 1001, "event_no": "EVT20261221000101", "result": "recovered", "reason": null, "processed_at": "2026-12-21 14:10:02" }
      ]
    },
    "blacklist_confirm": {
      "confirm_batch_id": 17,
      "blacklist_confirm_status": "pending",
      "blacklist_confirmed_at": null,
      "blacklist_confirmed_by": null,
      "blacklist_confirmed_by_name": null,
      "items": [
        { "list_entry_id": 2, "dimension": "ip", "value": "198.51.100.88", "list_type": "black", "reason": "初始化黑白冲突样本（黑名单优先拦截）", "expire_at": null, "created_by": 3, "created_by_name": "王策略", "created_at": "2026-12-21 09:00:00", "decision": null }
      ]
    }
  },
  "request_id": "req_20261221141001_a1b2c3"
}
```

- **错误码**：`10001`（原因 / 参数非法）、`10002`（`conclusion` 非法）、`30001`、`30002`（状态非 `reviewing`）、`30003`（来源非 `system_auto_reject` 或 `round_no < 2`）、`30008`（操作人 = `last_reopen_by`）、`40001`、`40002`（非持有人）、`40004`（同轮语义不一致）、通用码
- **处理步骤**：
  1. 鉴权 + 角色校验；查案件（`30001`）；`round_no = current_round`（`40001`）。
  2. 按 `(case_id, round_no, 'reverse')` 查已有动作行：
     - 存在且语义不一致（`conclusion` 不同）→ `40004`；
     - 存在且语义一致：`manual_reject` 或恢复批次 `finished_at IS NOT NULL` → 返回首次结果（`idempotent_replay: true`）；`manual_pass` 且 `finished_at IS NULL` → **续办**：锁批次行，跳过 `result IS NOT NULL` 的 `recovery_items`，仅处理 `result IS NULL` 项（逐项短事务），全部有结果后写 `overall_result`（存在 `failed` → `failed`，否则 `success`）、`finished_at`、计数，并写一次 `biz_recover` 审计（仅 `finished_at` 由空变非空时写），返回最终结果（`idempotent_replay: true`）；
     - 不存在 → 进入首次提交。
  3. 首次提交校验：`source='system_auto_reject'` 且 `round_no >= 2`（否则 `30003`）；`status='reviewing'` 且 `claimed_by = 当前 user_id`（否则 `30002` / `40002`）；`操作人 != last_reopen_by`（`30008`）。
  4. **主事务**（锁序同 API-10）：
     1. 锁案件行；更新 `risk_case`：`final_conclusion = conclusion`（`manual_pass` / `manual_reject`）、`closed_at = NOW()`；该案全部事件 `current_decision = ('manual_pass' ? 'pass' : 'reject')`、`biz_status`（放行 → `released`，维持拦截 → 保持 `blocked`）、`biz_updated_at`；
     2. `manual_pass` 时：本案全部事件直接出现的 5 维主体（`buyer_no` / `phone` / `ip` / `device_no` / `address` 去重）中当前生效黑名单条目冻结为候选快照：
        - 候选 0 条 → `blacklist_confirm_status='not_required'`、`blacklist_confirm_result='[]'`；
        - 否则 → `pending`，快照写入 `case_actions.blacklist_confirm_result`（每项含 `list_entry_id`, `dimension`, `value`, `list_type`, 加入人 / 时间 / 原因 / 到期日快照，`decision: null`）；
        - `manual_reject` 时保持默认 `not_required`；
     3. 写 `case_actions`（`reverse`，`round_no`，`conclusion`，`reason`，`before_state` / `after_state`，黑名单确认三列）；
     4. 写 `reverse` 审计（`object_type='case'`, `object_id=case_no`）；
     5. `manual_pass` 时创建 `recovery_batches`（`case_action_id = 本次 reverse 行 id` 唯一、`batch_no`、`initiated_by`、`finished_at=NULL`）与 `recovery_items`（本案全部事件的业务对象按 `(object_type, object_no)` 去重：`order` / `coupon` / `after_sale` / `login`；`result=NULL`）；提交主事务；
     6. 逐项短事务执行恢复（`SELECT ... FOR UPDATE` 锁对象 + 明细行；按 module-design §5.3 恢复矩阵判定 `recovered` / `not_required` / `failed`，`result`、`reason`、`processed_at` 同时提交）；
     7. 锁批次行写 `overall_result`、计数、`finished_at`；写一次 `biz_recover` 审计；
     8. 若中途进程/连接中断：已提交的主事务与逐项结果保留；重调本接口按步骤 2 续办。
  5. 返回。
- **并发 / 幂等**：语义比对仅 `conclusion`（`reason` 不参与）；`uk_case_round_action`、`uk_case_action`、`uk_batch_object` 兜底；「业务恢复」审计以 `finished_at` 由空变非空为界只写一次；改判审计只写首次。

### API-13 黑名单处理确认 `POST /api/cases/{case_no}/blacklist-confirm`

- **允许角色**：`reviewer`（任一审核员可完成 `pending` 批次，记录实际操作人）
- **用途 / 对应页面**：改判放行后强制弹出的「黑名单处理确认弹窗」（UI 4.3）；弹窗关闭后由案件详情 `pending_blacklist_confirm` 重新打开
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `confirm_batch_id` | int | 是 | 即本案件 `case_actions.id`（`action_type='reverse'`） |
| `items` | array | 是 | 逐项决策，必须覆盖候选快照全部条目且不重复：`[{ "list_entry_id": int, "decision": "keep" \| "remove" }]` |

```json
{
  "confirm_batch_id": 17,
  "items": [
    { "list_entry_id": 2, "decision": "keep" }
  ]
}
```

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case_no` | string | 案件编号 |
| `confirm_batch_id` | int | 批次 ID |
| `blacklist_confirm_status` | enum | `confirmed` |
| `blacklist_confirmed_at` | string | 确认时间 |
| `removed` | array | 本次移出条目：`[{ list_entry_id, dimension, value, list_type, removed_at }]`（全保留时为空数组） |
| `kept` | array | 本次保留条目：`[{ list_entry_id, dimension, value, list_type }]` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "case_no": "CASE202612210001",
    "confirm_batch_id": 17,
    "blacklist_confirm_status": "confirmed",
    "blacklist_confirmed_at": "2026-12-21 14:12:00",
    "removed": [],
    "kept": [{ "list_entry_id": 2, "dimension": "ip", "value": "198.51.100.88", "list_type": "black" }]
  },
  "request_id": "req_20261221141200_a1b2c3"
}
```

- **错误码**：`10001`（条目未覆盖候选 / 重复 / 非法 `decision`）、`30001`、`30004`（批次不存在、非本案件、非 `reverse` 行或状态非 `pending`）、`30007`（案件已归档）、`40005`（`remove` 条目状态变化，整批拒绝）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 锁 `case_actions` 行（`FOR UPDATE`），校验 `case_id` 匹配本案件、`action_type='reverse'`、`blacklist_confirm_status='pending'`，否则 `30004`；③ 案件 `status='archived'` → `30007`；④ 校验 `items` 覆盖候选快照全部 `list_entry_id` 且无重复（否则 `10001`）；⑤ 对 `decision='remove'` 的条目逐个锁 `list_entry` 行，校验存在、`status='active'`、`list_type='black'` 且未过期（`expire_at IS NULL OR expire_at > NOW()`），任一不满足 → 整批拒绝返回 `40005`（不写任何数据，批次保持 `pending`）；`decision='keep'` 不要求校验；⑥ 同事务：`remove` 项更新 `status='removed'`、`removed_by`、`removed_at`、`remove_reason='改判放行确认移出（案件 ' + case_no + '）'`；写 `blacklist_confirm_result`（各项 `decision`、确认时条目状态、`confirmed_by`、`confirmed_at`）、`blacklist_confirm_status='confirmed'`、`blacklist_confirmed_at`、`blacklist_confirm_by`；仅当至少 1 项 `remove` 时写 `blacklist_remove` 审计（`object_type='case'`, `object_id=case_no`），全保留不写移出审计；⑦ 提交返回。
- **并发 / 幂等**：锁行串行化；已处理批次再提交 → `30004`；`remove` 项状态变化整批失败可刷新后重提。

### API-14 手动归档 `POST /api/cases/{case_no}/archive`

- **允许角色**：`reviewer`
- **用途 / 对应页面**：右栏「归档」按钮（UI 4.3；二次确认弹窗提示终态，无原因输入）
- **Path 参数**：`case_no`。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `round_no` | int | 是 | 必须等于 `current_round` |
| `reason` | string | 否 | 选填（≤ 255 字）；不传时服务端写入固定文案「审核员确认手动归档」 |

```json
{ "round_no": 2 }
```

- **响应 `data`**：`{ case_id, case_no, status: "archived", current_round, archived_at, archived_by, archived_by_name, idempotent_replay }`

```json
{
  "code": 0,
  "message": "ok",
  "data": { "case_id": 88, "case_no": "CASE202612210001", "status": "archived", "current_round": 2, "archived_at": "2026-12-21 15:00:00", "archived_by": 2, "archived_by_name": "李复核", "idempotent_replay": false },
  "request_id": "req_20261221150000_a1b2c3"
}
```

- **错误码**：`10001`、`30001`、`30002`（状态非 `resolved` 且非归档）、`30005`（存在 `pending` 黑名单确认）、`30006`（存在未收尾恢复批次）、`30007`（已归档且非本人本轮重复）、`40001`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 锁案件行；③ `round_no = current_round`（`40001`）；④ 若 `(case_id, round_no, 'archive')` 已有动作行且状态 `archived` → 返回首次结果（`idempotent_replay: true`）；⑤ `status='archived'` → `30007`；非 `resolved` → `30002`；⑥ 前置校验：存在 `blacklist_confirm_status='pending'` 的 `case_actions` → `30005`；存在 `recovery_batches.finished_at IS NULL` → `30006`；⑦ 更新 `risk_case`：`status='archived'`、`archived_at=NOW()`、`archived_by=当前 user_id`；写 `case_actions`（`archive`）；写 `archive` 审计；⑧ 提交返回。
- **并发 / 幂等**：行锁 + 条件校验；同轮重复归档返回首次结果。

---

## 6. 事件仿真接口（`API-15` ~ `API-16`）

### API-15 运行仿真检测 `POST /api/simulate`

- **允许角色**：`reviewer` / `strategist`
- **用途 / 对应页面**：仿真页「运行仿真检测」（UI 4.5）；**完全隔离、零副作用**：只读当前生效规则 / 阈值 / 名单，不写事件、不写窗口、不建案、不刷大盘、不写审计
- **Path / Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `event_type` | enum | 是 | 五类事件之一 |
| `event_basic` | object | 否 | 展示用事件基本信息：`{ user_id?, ip?, device_id?, biz_no? }`，不参与判定 |
| `features` | object | 是 | 14 项特征值（键为特征名，必须齐全；数值型为 number，`same_user_login_ip_city_diff` 与 `is_proxy_or_idc_ip` 为 bool） |
| `sample_event_no` | string \| null | 否 | 引用历史样本快照时带上的样本事件编号（仅展示来源），手填为 `null` |
| `simulate_fault` | enum \| null | 否 | `timeout` / `exception` / `null`（「模拟异常」开关） |

```json
{
  "event_type": "coupon_receive",
  "event_basic": { "user_id": "U20261201001", "ip": "114.242.10.8", "device_id": "DEV-M01" },
  "features": {
    "user_reg_age_hours": 2,
    "same_device_reg_users_24h": 3,
    "same_ip_reg_users_24h": 3,
    "same_device_coupon_cnt_1h": 3,
    "same_ip_coupon_cnt_1h": 3,
    "same_user_coupon_cnt_1h": 3,
    "same_device_order_cnt_1h": 0,
    "same_user_unpaid_order_cnt_24h": 0,
    "same_user_login_ip_city_diff": false,
    "same_user_order_pay_cnt_1h": 0,
    "same_address_refund_users_30d": 0,
    "same_phone_refund_rate_24h": 0,
    "same_user_high_value_refund_cnt_7d": 0,
    "is_proxy_or_idc_ip": true
  },
  "sample_event_no": null,
  "simulate_fault": null
}
```

- **响应 `data`**（6 步链路，顺序对应 UI 4.5 的 6 步）

| 字段（步骤） | 类型 | 说明 |
| --- | --- | --- |
| `input`（① 输入特征值确认） | object | `{ event_type, event_basic, sample_event_no, features }`：本次实际参与判定的 14 项输入 |
| `input.rule_set` | object | `{ effective_count: 生效规则版本数, effective_rule_version_ids: [int], thresholds: { review, reject } }` |
| `list_check`（② 名单匹配检查） | object | `{ black_hit: [{ list_entry_id, dimension, value }], white_hit: [...], grey_hit: [...], grey_score: 30 \| 0, short_circuit: "black" \| "white" \| null }` |
| `rule_hits`（③ 命中规则明细） | array | `[{ rule_id, rule_code, rule_name, rule_version_id, version, score, matched_groups: [{ group_no, conditions: [{ feature, actual_value, op, compare_value }] }] }]` |
| `score`（④ 分值累加） | object | `{ grey_score, rules_score, raw_score, capped_score, cap_applied: bool }` |
| `risk_level`（⑤ 风险等级判定） | enum | `low` / `medium` / `high`（异常演练时按兜底等级返回） |
| `decision`（⑥ 最终决策动作 / 兜底结论） | object | `{ decision, degraded: bool, simulated_fault: null \| "timeout" \| "exception", note }`；`note` 固定提示「仅展示决策结论 / 兜底结论，不建案、不写事件流水、不计入大盘」 |
| `side_effect` | string | 固定 `"none"` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "input": {
      "event_type": "coupon_receive",
      "event_basic": { "user_id": "U20261201001", "ip": "114.242.10.8", "device_id": "DEV-M01" },
      "sample_event_no": null,
      "features": {
        "user_reg_age_hours": 2,
        "same_device_reg_users_24h": 3,
        "same_ip_reg_users_24h": 3,
        "same_device_coupon_cnt_1h": 3,
        "same_ip_coupon_cnt_1h": 3,
        "same_user_coupon_cnt_1h": 3,
        "same_device_order_cnt_1h": 0,
        "same_user_unpaid_order_cnt_24h": 0,
        "same_user_login_ip_city_diff": false,
        "same_user_order_pay_cnt_1h": 0,
        "same_address_refund_users_30d": 0,
        "same_phone_refund_rate_24h": 0,
        "same_user_high_value_refund_cnt_7d": 0,
        "is_proxy_or_idc_ip": true
      },
      "rule_set": {
        "effective_count": 3,
        "effective_rule_version_ids": [2, 3, 1],
        "thresholds": { "review": 60, "reject": 80 }
      }
    },
    "list_check": { "black_hit": [], "white_hit": [], "grey_hit": [], "grey_score": 0, "short_circuit": null },
    "rule_hits": [
      {"rule_id": 2, "rule_code": "R-DEV-001", "rule_name": "同设备注册聚集", "rule_version_id": 2, "version": 1, "score": 35, "matched_groups": [{"group_no": 1, "conditions": [{"feature": "same_device_reg_users_24h", "actual_value": 3, "op": ">=", "compare_value": 3}]}]},
      {"rule_id": 3, "rule_code": "R-CPN-001", "rule_name": "同设备高频领券", "rule_version_id": 3, "version": 1, "score": 35, "matched_groups": [{"group_no": 1, "conditions": [{"feature": "same_device_coupon_cnt_1h", "actual_value": 3, "op": ">=", "compare_value": 3}]}]},
      {
        "rule_id": 1,
        "rule_code": "R-NET-001",
        "rule_name": "新账号使用代理或机房网络",
        "rule_version_id": 1,
        "version": 1,
        "score": 30,
        "matched_groups": [
          {
            "group_no": 1,
            "conditions": [
              { "feature": "user_reg_age_hours", "actual_value": 2, "op": "<", "compare_value": 24 },
              { "feature": "is_proxy_or_idc_ip", "actual_value": true, "op": "==", "compare_value": true }
            ]
          }
        ]
      }
    ],
    "score": { "grey_score": 0, "rules_score": 100, "raw_score": 100, "capped_score": 100, "cap_applied": false },
    "risk_level": "high",
    "decision": { "decision": "reject", "degraded": false, "simulated_fault": null, "note": "仅展示决策结论，不建案、不写事件流水、不计入大盘" },
    "side_effect": "none"
  },
  "request_id": "req_20261221170000_a1b2c3"
}
```

- **错误码**：`10001`（缺少特征或类型错误）、`10002`（枚举非法）、`50002`（读取失败）。
- **处理步骤**：① 鉴权 + 角色校验；② 校验 `event_type`、`features` 14 项齐全与类型；③ 只加载 `enabled=1 AND event_type IN ('all', %s)` 的当前版本，参数为本笔事件类型。过滤后再按 `score DESC, id ASC` 取版本、计数与求值，名单短路也仅记录适用版本。在同一读视图取阈值与生效名单；④ 未模拟故障时按上述输入调用纯函数，否则仅展示分型兜底；⑤ 组装六步结果，禁止落库。
- **并发 / 幂等**：纯查询 + 纯函数；相同输入与相同生效配置下结果完全一致（无随机、无时钟、无历史窗口计算）；不写任何表，不改变大盘 / 案件 / 审计。

### API-16 历史样本快照列表 `GET /api/simulate/samples`

- **允许角色**：`reviewer` / `strategist`
- **用途 / 对应页面**：仿真页「引用历史样本快照」样本选择器（UI 4.5）
- **Query 参数**：`event_type`（可选，五类之一）、`keyword`（可选，匹配 `event_no` / `buyer_no`）、`page` / `page_size`（默认 20）
- **请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `list` | array | 取最近已判定且 `feature_snapshot` 非空的固化事件快照：`[{ sample_id, sample_event_no, event_type, event_time, decision, risk_score, risk_level, features }]`；`features` 即该事件的 14 项 `feature_snapshot`；按 `event_time DESC, id DESC` |
| `total` / `page` / `page_size` | int | 分页 |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      {
        "sample_id": 1001,
        "sample_event_no": "EVT20261221000101",
        "event_type": "coupon_receive",
        "event_time": "2026-12-21 10:15:30",
        "decision": "reject",
        "risk_score": 100,
        "risk_level": "high",
        "features": {
          "user_reg_age_hours": 2,
          "same_device_reg_users_24h": 3,
          "same_ip_reg_users_24h": 3,
          "same_device_coupon_cnt_1h": 3,
          "same_ip_coupon_cnt_1h": 3,
          "same_user_coupon_cnt_1h": 3,
          "same_device_order_cnt_1h": 0,
          "same_user_unpaid_order_cnt_24h": 0,
          "same_user_login_ip_city_diff": false,
          "same_user_order_pay_cnt_1h": 0,
          "same_address_refund_users_30d": 0,
          "same_phone_refund_rate_24h": 0,
          "same_user_high_value_refund_cnt_7d": 0,
          "is_proxy_or_idc_ip": true
        }
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221170100_a1b2c3"
}
```

- **错误码**：`10001`、`10002`（`event_type` 非法）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 条件 `decision IS NOT NULL AND feature_snapshot IS NOT NULL`（可选按事件类型 / 关键字）；③ 按 `event_time DESC, id DESC` 分页，取 `id, event_no, event_type, event_time, decision, risk_score, risk_level, feature_snapshot`；④ 返回。只读，无写入。
- **并发 / 幂等**：只读。

---

## 7. 态势大盘接口（`API-17` ~ `API-18`）

### API-17 业务态势 `GET /api/dashboard/overview`

- **允许角色**：任一已登录（`reviewer` / `strategist` / `admin`）
- **用途 / 对应页面**：大盘「业务态势」标签页（UI 4.2）：5 张指标卡、趋势折线、风险等级环形图、规则 TOP 10、最新事件滚屏；支持时间跨度切换与轮询
- **Query 参数**

| 参数 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `time_range` | enum | 否 | `today`（默认，北京时间当日 00:00:00 起）/ `7d`（近 7 自然日）/ `30d`（近 30 自然日）；非法 → `10002` |

- **请求体**：无
- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `range` | enum | 实际使用的时间跨度 |
| `generated_at` | string | 本次统计时间（北京时间） |
| `metrics.event_count` | int | 时间范围内已判定事件数（`decision IS NOT NULL`） |
| `metrics.intercept_rate` | number | 实时拦截率（%）= `reject` 数 ÷ `event_count` × 100，保留 2 位；分母 0 记 0 |
| `metrics.pending_case_count` | int | 当前实时待审案件数（`status='pending_review'`，不受 `time_range` 限制） |
| `metrics.auto_reject_count` | int | 时间范围内 `source='system_auto_reject'` 的案件数 |
| `metrics.estimated_recovered_amount` | string | 预估挽回资损：时间范围内 `current_decision='reject'` 且所属案件非 `pending_review` / `reviewing` 的事件 `subject_amount` 之和；改判放行后实时扣减（按 `current_decision` 聚合） |
| `trend.granularity` | enum | `today` → `hour`（各整点）；`7d` / `30d` → `day` |
| `trend.buckets` | array | `[{ label, event_count, reject_count, intercept_rate }]`，空桶补 0 |
| `risk_level_distribution` | object | `{ low, medium, high }`：时间范围内已判定事件的 `risk_level` 计数 |
| `rule_top10` | array | `[{ rule_id, rule_code, rule_name, hit_count }]`：时间范围内 `event_hits` 按 `rule_id` 聚合，降序取前 10 |
| `recent_events` | array | 最新 20 条已判定事件（不受 `time_range` 限制，`event_time DESC, id DESC`）：`[{ event_id, event_no, event_time, event_type, buyer_no, risk_score, decision, degraded }]` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "range": "today",
    "generated_at": "2026-12-21 16:00:00",
    "metrics": {
      "event_count": 1250,
      "intercept_rate": 8.42,
      "pending_case_count": 6,
      "auto_reject_count": 105,
      "estimated_recovered_amount": "184500.00"
    },
    "trend": {
      "granularity": "hour",
      "buckets": [
        { "label": "10:00", "event_count": 120, "reject_count": 9, "intercept_rate": 7.5 }
      ]
    },
    "risk_level_distribution": { "low": 900, "medium": 250, "high": 100 },
    "rule_top10": [
      { "rule_id": 1, "rule_code": "R-NET-001", "rule_name": "新账号使用代理或机房网络", "hit_count": 80 }
    ],
    "recent_events": [
      { "event_id": 1001, "event_no": "EVT20261221000101", "event_time": "2026-12-21 10:15:30", "event_type": "coupon_receive", "buyer_no": "U20261201001", "risk_score": 100, "decision": "reject", "degraded": false }
    ]
  },
  "request_id": "req_20261221160010_a1b2c3"
}
```

- **错误码**：`10001`、`10002`（`time_range` 非法）、通用码
- **处理步骤**：① 鉴权（三角色均可）；② 计算时间范围起止（北京时间自然日换算 UTC）；③ 单次只读视图（或顺序只读查询）：事件指标与趋势（`risk_event WHERE decision IS NOT NULL AND event_time BETWEEN ? AND ?`，按 `event_time` 分组计数）、等级分布、待审数（`risk_case`）、自动拦截案件数、挽回资损（按 `risk_event.current_decision='reject'` 且案件非待审 / 审核中 聚合 `subject_amount`）、规则 TOP 10（`event_hits` 单独按 `event_time` 范围聚合，避免连接放大）、最新 20 条；④ 返回。**只读，无写入**；轮询可重复调用。
- **并发 / 幂等**：只读；前端轮询防重叠（上一轮未返回跳过本轮），失败保留上一次数据由前端处理。

### API-18 降级监控 `GET /api/dashboard/degrade`

- **允许角色**：任一已登录
- **用途 / 对应页面**：大盘「降级监控」标签页（UI 4.2）：降级放行次数卡片 + 异常与兜底明细表（事件编号搜索、异常原因、兜底动作筛选、分页）
- **Query 参数**

| 参数 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `time_range` | enum | 否 | `today`（默认）/ `7d` / `30d`，作用于 `degrade_pass_count` 与明细时间范围 |
| `event_no` | string | 否 | 事件编号精确匹配 |
| `fault_type` | enum | 否 | `timeout` / `exception` |
| `fallback_action` | enum | 否 | `fail_open`（降级放行）/ `fail_closed`（转人审）；`fail_open` ↔ `degraded=1`，`fail_closed` ↔ `fault_type IS NOT NULL AND degraded=0` |
| `page` / `page_size` | int | 否 | 默认 1 / 20 |

- **请求体**：无
- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `range` | enum | 时间跨度 |
| `degrade_pass_count` | int | 时间范围内降级放行次数（`degraded=1` 的真实事件数，不含仿真） |
| `list` | array | 异常兜底明细（`fault_type IS NOT NULL AND decision IS NOT NULL`）：`[{ event_id, event_no, event_time, event_type, buyer_no, fault_type, fallback_action, degraded, decision, case_id, case_no }]`，按 `event_time DESC, id DESC` |
| `total` / `page` / `page_size` | int | 分页 |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "range": "today",
    "degrade_pass_count": 1,
    "list": [
      { "event_id": 1005, "event_no": "EVT20261221000105", "event_time": "2026-12-21 11:00:00", "event_type": "login", "buyer_no": "U20261201001", "fault_type": "timeout", "fallback_action": "fail_open", "degraded": true, "decision": "pass", "case_id": null, "case_no": null }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221160020_a1b2c3"
}
```

- **错误码**：`10001`、`10002`、通用码
- **处理步骤**：① 鉴权（任一已登录）；② 计算时间范围；③ 统计降级放行次数；④ 明细按条件分页查询 `risk_event WHERE fault_type IS NOT NULL AND decision IS NOT NULL`；⑤ 返回。只读。
- **并发 / 幂等**：只读。

---

## 8. 规则与阈值接口（`API-19` ~ `API-26`）

### API-19 规则列表 `GET /api/rules`

- **允许角色**：`strategist`
- **用途 / 对应页面**：策略配置「规则集」标签页列表与筛选（UI 4.4）
- **Query 参数**：`keyword`（匹配 `rule_code` / `rule_name`，≤ 64 位，可选）、`event_type`（`all` 或五类之一，可选）、`enabled`（`0` / `1`，可选）、`page` / `page_size`
- **请求体**：无

- **响应 `data`**：`Page`，`list` 为 `RuleItem[]`（§1.5，不含 `conditions`）；排序 `enabled DESC, score DESC, id ASC`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      { "rule_id": 1, "rule_code": "R-NET-001", "rule_name": "新账号使用代理或机房网络", "event_type": "all", "score": 30, "enabled": true, "version": 1, "created_by": 3, "updated_by": 3, "created_at": "2026-12-21 09:00:00", "updated_at": "2026-12-21 09:00:00" }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221172000_a1b2c3"
}
```

- **错误码**：`10001`、`10002`、通用码（`30201` 非策略师）
- **处理步骤**：① 鉴权 + 角色校验；② 按条件查询 `risk_rule`（`idx_enabled_score_id` 等）分页；③ 返回。只读。
- **并发 / 幂等**：只读。

### API-20 规则详情 `GET /api/rules/{id}`

- **允许角色**：`strategist`
- **用途 / 对应页面**：规则编辑子页加载（UI 4.4）
- **Path 参数**：`id`（规则主键 `rule_id`）。**Query 参数**：无。**请求体**：无

- **响应 `data`**：`RuleDetail`（`RuleItem` + `conditions`，见 §1.5）

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "rule_id": 1,
    "rule_code": "R-NET-001",
    "rule_name": "新账号使用代理或机房网络",
    "event_type": "all",
    "conditions": {
      "groups": [
        {
          "logic": "AND",
          "conditions": [
            { "feature": "user_reg_age_hours", "op": "<", "value": 24 },
            { "feature": "is_proxy_or_idc_ip", "op": "==", "value": true }
          ]
        }
      ]
    },
    "score": 30,
    "enabled": true,
    "version": 1,
    "created_by": 3,
    "updated_by": 3,
    "created_at": "2026-12-21 09:00:00",
    "updated_at": "2026-12-21 09:00:00"
  },
  "request_id": "req_20261221172100_a1b2c3"
}
```

- **错误码**：`30301`（规则不存在）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 按 `id` 查 `risk_rule`（不存在 `30301`）；③ 返回。
- **并发 / 幂等**：只读。

### API-21 新增规则 `POST /api/rules`

- **允许角色**：`strategist`
- **用途 / 对应页面**：规则编辑页新增保存即启用，v1 快照与审计同事务写入，下一笔适用事件生效。保存后可至仿真页验证，API-23 只用于后续启停。
- **Path / Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `rule_code` | string | 是 | 2~32 位大写字母 / 数字 / 连字符，唯一（冲突 `20006`）；创建后不可改 |
| `rule_name` | string | 是 | 2~40 字 |
| `event_type` | enum | 是 | `all` 或五类之一 |
| `conditions` | object | 是 | 两层受限 AST（白名单见 §1.5）；非法 → `10003`（提示组号与条件序号） |
| `score` | int | 是 | 1~100 整数 |
| `change_reason` | string | 是 | 5~200 字 |
| `verify_method` | enum | 是 | `simulation` / `replay` / `experience` |

```json
{
  "rule_code": "R-REF-001",
  "rule_name": "同地址高频退款",
  "event_type": "after_sale_apply",
  "conditions": {
    "groups": [
      { "logic": "AND", "conditions": [ { "feature": "same_address_refund_users_30d", "op": ">=", "value": 3 } ] }
    ]
  },
  "score": 45,
  "change_reason": "新增大额退款聚集规则，保存后用独立样本核对",
  "verify_method": "simulation"
}
```

- **响应 `data`**：`RuleItem`（`enabled: true`, `version: 1`）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "rule_id": 6, "rule_code": "R-REF-001", "rule_name": "同地址高频退款", "event_type": "after_sale_apply", "score": 45, "enabled": true, "version": 1, "created_by": 3, "updated_by": 3, "created_at": "2026-12-21 15:10:00", "updated_at": "2026-12-21 15:10:00" },
  "request_id": "req_20261221151000_a1b2c3"
}
```

- **错误码**：`10001`、`10002`、`10003`（AST / 分值非法）、`20006`（规则编码已存在）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验字段与 AST、分值、原因 / 验证方式（失败 `10001` / `10002` / `10003`）；③ 校验 `rule_code` 唯一（冲突 `20006`）；④ **单事务**：插入 `risk_rule`（`enabled=1`, `version=1`, `created_by = updated_by = 当前 user_id`）；插入 `rule_version`（`version=1`, `change_type='create'`, `enabled=1`, 原因、验证方式、操作人、用户名快照）；写 `rule_change` 审计（`object_type='rule'`, `object_id=rule_code`，`before_json=null`，`after_json` 含版本、条件、分值、启停、原因、验证方式）；提交；⑤ 返回。
- **并发 / 幂等**：`uk_rule_code` 防重复创建；重复提交 → `20006`；不提供幂等重放。

### API-22 编辑规则 `PUT /api/rules/{id}`

- **允许角色**：`strategist`
- **用途 / 对应页面**：规则编辑页「保存」（UI 4.4）；**启用中规则保存即对后续事件生效（热改）**，不影响历史证据；版本冲突弹窗「保留当前内容 / 重新加载」
- **Path 参数**：`id`（规则主键）。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `version` | int | 是 | 编辑起始版本号，乐观锁；不匹配 → `40006` |
| `rule_name` | string | 是 | 2~40 字 |
| `event_type` | enum | 是 | `all` 或五类之一 |
| `conditions` | object | 是 | 两层受限 AST（同 API-21） |
| `score` | int | 是 | 1~100 整数 |
| `change_reason` | string | 是 | 5~200 字 |
| `verify_method` | enum | 是 | `simulation` / `replay` / `experience` |

```json
{
  "version": 1,
  "rule_name": "新账号使用代理或机房网络",
  "event_type": "all",
  "conditions": {
    "groups": [
      { "logic": "AND", "conditions": [ { "feature": "user_reg_age_hours", "op": "<", "value": 24 }, { "feature": "is_proxy_or_idc_ip", "op": "==", "value": true } ] }
    ]
  },
  "score": 35,
  "change_reason": "大促期间上调代理 IP 规则分值 30→35",
  "verify_method": "replay"
}
```

- **响应 `data`**：`RuleItem`（`version` 已递增为 2）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "rule_id": 1, "rule_code": "R-NET-001", "rule_name": "新账号使用代理或机房网络", "event_type": "all", "score": 35, "enabled": true, "version": 2, "created_by": 3, "updated_by": 3, "created_at": "2026-12-21 09:00:00", "updated_at": "2026-12-21 15:20:00" },
  "request_id": "req_20261221152000_a1b2c3"
}
```

- **错误码**：`10001`、`10002`、`10003`、`30301`、`40006`（版本冲突，`data.latest_version` / `data.your_version`）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验字段（`10001` / `10002` / `10003`）；③ **单事务**：`SELECT ... FROM risk_rule WHERE id=? FOR UPDATE`（不存在 `30301`）；若 `version != 当前 version` → 回滚返回 `40006`（`data: { "latest_version": 当前版本, "your_version": 请求 version }`）；更新 `risk_rule`（条件、分值、名称、适用事件、`version = version + 1`、`updated_by`、`updated_at`）；插入 `rule_version`（新版本号、`change_type='edit'`、当前 `enabled`、原因、验证方式、操作人）；写 `rule_change` 审计（前后快照）；提交；④ 返回。
- **并发 / 幂等**：行锁 + 版本号条件更新；并发两个编辑仅一个成功，另一个 `40006`；不提供幂等重放。

### API-23 启用 / 停用规则 `POST /api/rules/{id}/toggle`

- **允许角色**：`strategist`
- **用途 / 对应页面**：规则列表启用开关（`el-switch` 点击前弹「启停原因确认弹窗」，必填变更原因与验证方式）（UI 4.4）
- **Path 参数**：`id`（规则主键）。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `enabled` | bool | 是 | 目标启停状态：`true` 启用 / `false` 停用 |
| `change_reason` | string | 是 | 5~200 字 |
| `verify_method` | enum | 是 | `simulation` / `replay` / `experience` |

```json
{ "enabled": false, "change_reason": "核查退款误拦样本，暂时停用规则", "verify_method": "simulation" }
```

- **响应 `data`**：`RuleItem`（`enabled` 为目标值、`version` +1）；若已处于目标状态则原样返回并带 `idempotent_replay: true`（不写版本 / 审计）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "rule_id": 6, "rule_code": "R-REF-001", "rule_name": "同地址高频退款", "event_type": "after_sale_apply", "score": 45, "enabled": false, "version": 2, "created_by": 3, "updated_by": 3, "created_at": "2026-12-21 15:10:00", "updated_at": "2026-12-21 15:25:00" },
  "request_id": "req_20261221152500_a1b2c3"
}
```

- **错误码**：`10001`（缺原因 / 验证方式）、`10002`（`enabled` 非布尔）、`30301`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验字段；③ **单事务**：锁 `risk_rule` 行（不存在 `30301`）；若 `enabled == 目标值` → 直接返回当前规则（`idempotent_replay: true`）；否则更新 `enabled`、`version+1`、`updated_by`；插入 `rule_version`（`change_type='toggle'`、目标 `enabled`、条件 / 分值快照、原因、验证方式、操作人）；写 `rule_change` 审计（前后快照）；提交；④ 返回。
- **并发 / 幂等**：行锁；已处于目标状态不重复写；新规则启用后对后续事件即时生效，无需重启 / 缓存刷新。

### API-24 规则变更留痕 `GET /api/rules/{id}/versions`

- **允许角色**：`strategist`
- **用途 / 对应页面**：规则编辑页右侧「变更留痕」时间线（只读，无差异对比、无回滚按钮）（UI 4.4）
- **Path 参数**：`id`。**Query 参数**：`page` / `page_size`。**请求体**：无

- **响应 `data`**：`Page`，`list` 为 `RuleVersionItem[]`（§1.5），按 `version DESC`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      {
        "version_id": 2,
        "rule_id": 1,
        "rule_code": "R-NET-001",
        "rule_name": "新账号使用代理或机房网络",
        "event_type": "all",
        "version": 2,
        "change_type": "edit",
        "conditions": { "groups": [ { "logic": "AND", "conditions": [ { "feature": "user_reg_age_hours", "op": "<", "value": 24 }, { "feature": "is_proxy_or_idc_ip", "op": "==", "value": true } ] } ] },
        "score": 35,
        "enabled": true,
        "change_reason": "大促期间上调代理 IP 规则分值 30→35",
        "verify_method": "replay",
        "user_id": 3,
        "username": "strategist_a",
        "created_at": "2026-12-21 15:20:00"
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221152600_a1b2c3"
}
```

- **错误码**：`30301`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 确认规则存在（`30301`）；③ 查 `rule_version WHERE rule_id=? ORDER BY version DESC` 分页；④ 返回。
- **并发 / 幂等**：只读。

### API-25 读取阈值 `GET /api/thresholds`

- **允许角色**：`strategist`
- **用途 / 对应页面**：策略配置顶部「全局判定阈值」卡片（UI 4.4）
- **Path / Query 参数**：无；**请求体**：无

- **响应 `data`**：`ThresholdItem`（§1.5）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "review_threshold": 60, "reject_threshold": 80, "version": 1, "change_reason": "系统初始化默认阈值", "verify_method": "experience", "pending_case_baseline": 0, "updated_by": 3, "updated_by_name": "王策略", "updated_at": "2026-12-21 09:00:00" },
  "request_id": "req_20261221152700_a1b2c3"
}
```

- **错误码**：通用码
- **处理步骤**：① 鉴权 + 角色校验；② 读 `threshold_config WHERE id=1` 并关联 `users` 取姓名；③ 返回。只读。
- **并发 / 幂等**：只读。

### API-26 修改阈值 `PUT /api/thresholds`

- **允许角色**：`strategist`
- **用途 / 对应页面**：阈值编辑弹窗（UI 4.4）；`0 < 人审 < 拦截 < 100`，必填变更原因与验证方式
- **Path / Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `version` | int | 是 | 当前配置版本号（乐观锁）；不匹配 → `40006` |
| `review_threshold` | int | 是 | 人审阈值，1~98 |
| `reject_threshold` | int | 是 | 拦截阈值，2~99；须满足 `0 < review_threshold < reject_threshold < 100`，否则 `10003` |
| `change_reason` | string | 是 | 5~200 字 |
| `verify_method` | enum | 是 | `simulation` / `replay` / `experience` |

```json
{ "version": 1, "review_threshold": 60, "reject_threshold": 75, "change_reason": "大促期间下调拦截阈值以提升召回", "verify_method": "replay" }
```

- **响应 `data`**：`ThresholdItem`（`version` 已 +1，`pending_case_baseline` 为保存瞬间待审 + 审核中案件总数）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "review_threshold": 60, "reject_threshold": 75, "version": 2, "change_reason": "大促期间下调拦截阈值以提升召回", "verify_method": "replay", "pending_case_baseline": 6, "updated_by": 3, "updated_by_name": "王策略", "updated_at": "2026-12-21 15:30:00" },
  "request_id": "req_20261221153000_a1b2c3"
}
```

- **错误码**：`10001`、`10002`、`10003`（阈值不满足 `0 < 人审 < 拦截 < 100`）、`40006`（版本冲突，`data.latest_version` / `data.your_version`）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验阈值关系（`10003`）、原因 / 验证方式（`10001`）；③ **单事务**：`SELECT ... FROM threshold_config WHERE id=1 FOR UPDATE`；版本不符 → `40006`；统计 `pending_case_baseline = SELECT COUNT(*) FROM risk_case WHERE status IN ('pending_review','reviewing')`；更新阈值、`version+1`、原因、验证方式、基线、`updated_by`、`updated_at`；写 `threshold_change` 审计（前后阈值、原因、验证方式、人审量基线）；提交；④ 返回。
- **并发 / 幂等**：行锁 + 版本校验；新阈值对后续事件即时生效，历史事件阈值快照不变。

---

## 9. 名单库接口（`API-27` ~ `API-32`）

### API-27 名单列表 `GET /api/lists`

- **允许角色**：`strategist`
- **用途 / 对应页面**：多维名单库列表、筛选（类型 / 维度 / 生效状态 / 主体值搜索）与分页（UI 4.4）
- **Query 参数**

| 参数 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `list_type` | enum | 否 | `black` / `white` / `grey` |
| `dimension` | enum | 否 | `user` / `phone` / `ip` / `device` / `address` |
| `effective_status` | enum | 否 | `active` / `expired` / `removed`（读时派生表达式筛选） |
| `keyword` | string | 否 | 主体值 `value` 模糊搜索（≤ 255） |
| `page` / `page_size` | int | 否 | 默认 1 / 20 |

- **请求体**：无
- **响应 `data`**：`Page`，`list` 为 `ListEntryItem[]`（§1.5）；排序 `created_at DESC, id DESC`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      { "id": 6, "list_type": "grey", "dimension": "ip", "value": "203.0.113.55", "reason": "初始化已到期灰名单样本（读时派生为 expired）", "expire_at": "2026-01-01 00:00:00", "effective_status": "expired", "created_by": 3, "created_by_name": "王策略", "created_at": "2026-12-21 09:00:00", "removed_by": null, "removed_by_name": null, "removed_at": null, "remove_reason": null }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221174000_a1b2c3"
}
```

- **错误码**：`10001`、`10002`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 按条件查询 `list_entry`，`effective_status` 用读时派生表达式：`status='removed'` → removed；`status='active' AND expire_at IS NOT NULL AND expire_at <= NOW()` → expired；否则 active；③ 分页返回。
- **并发 / 幂等**：只读。

### API-28 单条新增名单 `POST /api/lists`

- **允许角色**：`strategist`
- **用途 / 对应页面**：名单库「新增名单」弹窗（UI 4.4）；黑 / 白默认永久，灰默认「当前日期 + 30 自然日」
- **Path / Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `list_type` | enum | 是 | `black` / `white` / `grey` |
| `dimension` | enum | 是 | `user`（买家编号 `buyer_no`）/ `phone`（11 位数字）/ `ip`（IPv4）/ `device`（`device_no`）/ `address`（2~255 字） |
| `value` | string | 是 | 按维度校验格式，≤ 255 字符 |
| `reason` | string | 是 | 2~200 字 |
| `expire_at` | string \| null | 否 | 到期日期；不传或 `null` 时：`black` / `white` → 永久（`null`），`grey` → 当前北京时间自然日 + 30 天的 `23:59:59`（包含该秒，UTC 入库存到该秒末 .999；批量导入和重激活同口径） |

```json
{ "list_type": "grey", "dimension": "phone", "value": "13900002222", "reason": "疑似羊毛党号码，观察 30 天", "expire_at": null }
```

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `list_entry` | object | `ListEntryItem`（§1.5；`expire_at` 返回实际生效值） |
| `reactivated` | bool | `true` 表示命中原同键记录（已失效 / 已移出）就地重激活；`false` 表示新建 |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list_entry": { "id": 5, "list_type": "grey", "dimension": "phone", "value": "13900002222", "reason": "疑似羊毛党号码，观察 30 天", "expire_at": "2027-01-20 23:59:59", "effective_status": "active", "created_by": 3, "created_by_name": "王策略", "created_at": "2026-12-21 15:40:00", "removed_by": null, "removed_by_name": null, "removed_at": null, "remove_reason": null },
    "reactivated": false
  },
  "request_id": "req_20261221154000_a1b2c3"
}
```

- **错误码**：`10001`（值格式 / 原因长度非法）、`10002`、`20004`（同键已生效）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验枚举、值格式、原因；③ **单事务**：按 `(dimension, value, list_type)` 行锁查询 `list_entry`（`FOR UPDATE`）：
  - 无记录 → `INSERT`（`status='active'`, `created_by=当前 user_id`, `created_at=NOW()`, `expire_at` 按默认规则）；
  - 已生效 → `20004`「名单已存在」；
  - 已失效 / 已移出 → 就地重激活：`status='active'`、`reason=新原因`、`expire_at=本次到期日`、`created_by=当前操作人`、`created_at=NOW()`、`updated_at=NOW()`，清空 `removed_by` / `removed_at` / `remove_reason`（主键 `id` 不变）；
  - 提交；④ 返回 `ListEntryItem` 与 `reactivated`。单条新增不写 `audit_log`。
- **并发 / 幂等**：`uk_dim_val_type` + 行锁；并发重复新增仅一个成功，另一个返回 `20004`。

### API-29 编辑名单 `PUT /api/lists/{id}`

- **允许角色**：`strategist`
- **用途 / 对应页面**：名单库「编辑名单」弹窗（仅 `active` 行可用；主体值只读；可改原因与到期日期）（UI 4.4）
- **Path 参数**：`id`（名单主键）。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `reason` | string | 是 | 2~200 字 |
| `expire_at` | string \| null | 否 | 新到期日期；`null` 表示永久；格式同 API-28 |

```json
{ "reason": "复核为正常号码，延长观察期", "expire_at": "2027-02-20" }
```

- **响应 `data`**：`ListEntryItem`（§1.5）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "id": 5, "list_type": "grey", "dimension": "phone", "value": "13900002222", "reason": "复核为正常号码，延长观察期", "expire_at": "2027-02-20 23:59:59", "effective_status": "active", "created_by": 3, "created_by_name": "王策略", "created_at": "2026-12-21 15:40:00", "removed_by": null, "removed_by_name": null, "removed_at": null, "remove_reason": null },
  "request_id": "req_20261221154500_a1b2c3"
}
```

- **错误码**：`10001`、`30009`（当前为 `expired` / `removed`，不可编辑）、`30301`（名单不存在）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验字段；③ **单事务**：锁 `list_entry` 行（不存在 `30301`）；读时派生若 `effective_status != 'active'` → `30009`（编辑不可；`list_type` / `dimension` / `value` 不可改）；更新 `reason`、`expire_at`、`updated_at`；提交；④ 返回。不写 `audit_log`。
- **并发 / 幂等**：行锁；过期 / 移出状态拒绝。

### API-30 移出名单 `POST /api/lists/{id}/remove`

- **允许角色**：`strategist`
- **用途 / 对应页面**：名单库「移出」确认弹窗（必填移出原因；逻辑删除保留历史）（UI 4.4）
- **Path 参数**：`id`（名单主键）。**Query 参数**：无
- **请求体**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `remove_reason` | string | 是 | 2~200 字 |

```json
{ "remove_reason": "误杀已核实，移出黑名单" }
```

- **响应 `data`**：`ListEntryItem`（`effective_status: "removed"`，含移出人 / 时间 / 原因）

```json
{
  "code": 0,
  "message": "ok",
  "data": { "id": 2, "list_type": "black", "dimension": "ip", "value": "198.51.100.88", "reason": "初始化黑白冲突样本（黑名单优先拦截）", "expire_at": null, "effective_status": "removed", "created_by": 3, "created_by_name": "王策略", "created_at": "2026-12-21 09:00:00", "removed_by": 3, "removed_by_name": "王策略", "removed_at": "2026-12-21 15:50:00", "remove_reason": "误杀已核实，移出黑名单" },
  "request_id": "req_20261221155000_a1b2c3"
}
```

- **错误码**：`10001`、`30009`（非生效中状态不可移出）、`30301`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 校验 `remove_reason`；③ **单事务**：锁 `list_entry` 行（不存在 `30301`）；派生 `effective_status != 'active'` → `30009`；更新 `status='removed'`、`removed_by`、`removed_at=NOW()`、`remove_reason`、`updated_at`；写 `blacklist_remove` 审计（`object_type='list_entry'`, `object_id=str(id)`，前后快照）；提交；④ 返回。
- **并发 / 幂等**：行锁；已移出再次移出 → `30009`。移出为逻辑删除，记录保留（`expired` / `removed` 记录同键再次新增时走重激活）。

### API-31 批量导入名单 `POST /api/lists/import`

- **允许角色**：`strategist`
- **用途 / 对应页面**：名单库「批量导入」弹窗（拖拽 `.xlsx` / `.csv`，固定 5 列，整批原子校验）（UI 4.4）
- **Path / Query 参数**：无
- **请求体（`multipart/form-data`）**

| 字段 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `file` | file | 是 | `.xlsx` 或 `.csv`，≤ 2 MB、≤ 1000 行；列顺序固定：`名单类型, 维度, 值, 原因, 到期日`（末列可空）；名单类型接受 `black/white/grey` 或 `黑名单/白名单/灰名单`，维度接受 `user/phone/ip/device/address` 或 `账号/手机号/IP/设备/地址`；首个表头行支持与模板一致（或首行为数据） |

- **响应 `data`（校验通过且全部入库）**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `total_rows` | int | 数据行数 |
| `inserted_count` | int | 新增条数 |
| `reactivated_count` | int | 同键已失效 / 已移出就地重激活条数 |
| `imported_count` | int | 入库总数（`inserted + reactivated`） |
| `errors` | array | 固定空数组 `[]` |

```json
{
  "code": 0,
  "message": "ok",
  "data": { "total_rows": 5, "inserted_count": 3, "reactivated_count": 2, "imported_count": 5, "errors": [] },
  "request_id": "req_20261221155500_a1b2c3"
}
```

- **失败响应示例（`20005`，整批零入库）**

```json
{
  "code": 20005,
  "message": "批量导入校验失败",
  "data": {
    "total_rows": 5,
    "inserted_count": 0,
    "reactivated_count": 0,
    "imported_count": 0,
    "errors": [
      { "row_no": 3, "column": "维度", "message": "维度取值非法", "raw_value": "email" },
      { "row_no": 5, "column": "主体值", "message": "同文件内重复（同维度同值同类型）", "raw_value": "DEV-BLK-001" }
    ]
  },
  "request_id": "req_20261221155510_a1b2c3"
}
```

- **错误码**：`10001`（文件缺失 / 类型 / 大小 / 列数非法）、`20005`（任一行校验失败或同键已生效，`data.errors` 列出全部错误行号与原因）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 读取文件 → 逐行解析 5 列 → 行级校验（枚举、值格式、原因长度、到期日格式；行级默认到期日同 API-28）；③ 批内重复校验（`dimension + value + list_type` 同一文件出现 ≥ 2 次 → 两行均判错）；④ 按 `(dimension, value, list_type)` 排序去重键后逐个 `SELECT ... FOR UPDATE` 查询库内记录：已生效 → 该行判错「已存在生效名单」；已失效 / 已移出 → 标记重激活；不存在 → 标记新增；⑤ 汇总错误：若 `errors` 非空 → **整批拒绝**（不写任何数据），返回 `20005`；⑥ 全部通过 → **单事务**执行全部新增 / 就地重激活（重激活：`status='active'`、新 `reason`、新 `expire_at`、`created_by`、`created_at=now`、清空 `removed_*`）；写 `list_import` 审计（`object_type='list_import_batch'`、`object_id=batch_no`、`after_json` 含总行数、新增 / 重激活计数及重激活条目前后状态）；提交；⑦ 返回。
- **并发 / 幂等**：行锁 + `uk_dim_val_type`；任意一行失败整批回滚；同一文件重复导入时已生效行会判为错误行整批拒绝（不会重复入库）。

### API-32 下载导入模板 `GET /api/lists/import-template`

- **允许角色**：`strategist`
- **用途 / 对应页面**：批量导入弹窗「下载固定 5 列模板」（UI 4.4）
- **Path / Query 参数**：无；**请求体**：无
- **响应**：**非 JSON 信封**——成功时返回文件流：`Content-Type: text/csv; charset=utf-8`（带 UTF-8 BOM），`Content-Disposition: attachment; filename="list-import-template.csv"`；文件内容为表头 + 1 行示例：

```text
名单类型,维度,值,原因,到期日
黑名单,设备,DEV-BLK-002,批量导入已知黑产设备,
灰名单,手机号,13900002222,疑似羊毛党号码,2027-01-20
```

- **错误码**：失败时仍返回统一 JSON 信封：`30101` ~ `30301`、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 生成固定 5 列 CSV（含 BOM）；③ 以附件流返回。
- **并发 / 幂等**：只读，可重复下载。

---

## 10. 审计日志接口（`API-33` ~ `API-35`）

### API-33 审计日志列表 `GET /api/audit-logs`

- **允许角色**：`admin`
- **用途 / 对应页面**：审计日志中心筛选表格（操作类型 / 操作人 / 对象编号 / 时间范围 + 分页）（UI 4.6）；**严格只读**
- **Query 参数**

| 参数 | 类型 | 必填 | 校验 / 说明 |
| --- | --- | --- | --- |
| `action_type` | enum | 否 | 9 类之一：`reopen` / `reverse` / `biz_recover` / `blacklist_remove` / `archive` / `rule_change` / `threshold_change` / `manual_dispose` / `list_import` |
| `operator` | string | 否 | 操作人用户名模糊匹配 `username_snapshot`（≤ 64） |
| `object_id` | string | 否 | 对象编号模糊匹配（如 `CASE...`、`R-CPN-001`、`list_entry` 主键） |
| `start_time` / `end_time` | string | 否 | 北京时间 `YYYY-MM-DD HH:mm:ss`，按 `created_at` |
| `page` / `page_size` | int | 否 | 默认 1 / 20 |

- **请求体**：无
- **响应 `data`**：`Page`，`list` 为 `AuditLogItem[]`（§1.5），排序 `created_at DESC, id DESC`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      { "audit_id": 120, "chain_seq": 120, "action_type": "reverse", "user_id": 2, "username": "reviewer_b", "object_type": "case", "object_id": "CASE202612210001", "summary": "自动拦截 → 人工改判放行", "reason": "核实为共享 Wi-Fi 误杀", "request_id": "req_20261221141000_0002", "created_at": "2026-12-21 14:10:01" }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221180000_a1b2c3"
}
```

- **错误码**：`10001`（时间范围 / 分页非法）、`10002`（`action_type` 非法）、通用码（`30201` 非管理员）
- **处理步骤**：① 鉴权 + 角色校验；② 按条件查 `audit_log`（`idx_action_created_id`、`idx_user_created_id`、`idx_object_created_id`、`idx_created_id`）分页；③ 组装 `summary` 返回。
- **并发 / 幂等**：只读；无任何增删改入口。

### API-34 审计日志详情 `GET /api/audit-logs/{id}`

- **允许角色**：`admin`
- **用途 / 对应页面**：审计详情弹窗（元数据 + 变更前 / 变更后对比）（UI 4.6）
- **Path 参数**：`id`（审计主键 `audit_log.id`）。**Query 参数**：无。**请求体**：无

- **响应 `data`**：`AuditLogItem`（§1.5）追加 `prev_hash`、`record_hash`、`before_json`、`after_json`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "audit_id": 120,
    "chain_seq": 120,
    "action_type": "reverse",
    "user_id": 2,
    "username": "reviewer_b",
    "object_type": "case",
    "object_id": "CASE202612210001",
    "summary": "自动拦截 → 人工改判放行",
    "reason": "核实为共享 Wi-Fi 误杀",
    "request_id": "req_20261221141000_0002",
    "created_at": "2026-12-21 14:10:01",
    "prev_hash": "0000000000000000000000000000000000000000000000000000000000000000",
    "record_hash": "3f2a9c0d5e7b1a4c6d8e0f2a4b6c8d0e2f4a6b8c0d2e4f6a8b0c2d4e6f8a0b2c",
    "before_json": { "final_conclusion": "auto_reject", "current_decision": "reject", "case_status": "resolved" },
    "after_json": { "final_conclusion": "manual_pass", "current_decision": "pass", "case_status": "resolved", "recovery_batch_no": "REC202612210001", "blacklist_confirm_status": "pending" }
  },
  "request_id": "req_20261221180100_a1b2c3"
}
```

- **错误码**：`30301`（审计记录不存在）、通用码
- **处理步骤**：① 鉴权 + 角色校验；② 按 `id` 查 `audit_log`（不存在 `30301`）；③ 返回完整记录。
- **并发 / 幂等**：只读。

### API-35 校验审计哈希链 `GET /api/audit-logs/verify`

- **允许角色**：`admin`
- **用途 / 对应页面**：审计日志中心完整性自检（运维 / 答辩核验）；只读
- **Path / Query 参数**：无；**请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `valid` | bool | 全链连续、前摘要一致且末尾与 `audit_head` 一致为 `true` |
| `checked_count` | int | 已核对记录数（截至 `audit_head.last_seq`） |
| `head_seq` | int | `audit_head.last_seq` |
| `last_hash` | string | `audit_head.last_hash` |
| `first_bad_seq` | int \| null | 首个异常链序号；无异常为 `null` |
| `message` | string | 结果说明（如「哈希链连续完整」/「第 N 条 record_hash 不匹配」） |

```json
{
  "code": 0,
  "message": "ok",
  "data": { "valid": true, "checked_count": 128, "head_seq": 128, "last_hash": "3f2a9c0d5e7b1a4c6d8e0f2a4b6c8d0e2f4a6b8c0d2e4f6a8b0c2d4e6f8a0b2c", "first_bad_seq": null, "message": "哈希链连续完整" },
  "request_id": "req_20261221180200_a1b2c3"
}
```

- **错误码**：通用码
- **处理步骤**：① 鉴权 + 角色校验；② 读 `audit_head`（`id=1`）；③ 按 `chain_seq ASC` 顺序扫描 `audit_log`，逐条重算 `record_hash = SHA-256(prev_hash + 规范化记录内容)` 并核对 `prev_hash` 与前一条 `record_hash` 连续；④ 比对末条 `record_hash` 与 `audit_head.last_hash`、条数与 `last_seq`；⑤ 返回结果（首个异常即停，`first_bad_seq` 置该序号）。只读、不加锁（允许与写入并发，结果以扫描时刻为准）。
- **并发 / 幂等**：只读可重复调用。

---

## 11. 系统与账号配置接口（`API-36` ~ `API-37`）

### API-36 预置账号列表 `GET /api/system/accounts`

- **允许角色**：`admin`
- **用途 / 对应页面**：系统与账号配置页上半区「预置账号列表」（只读，无启用 / 停用 / 删除入口）（UI 4.7）
- **Query 参数**：`page` / `page_size`（可选，默认 1 / 20）。**请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `list` | array | `[{ user_id, username, display_name, role, status, created_at }]`，按 `id ASC` |
| `total` / `page` / `page_size` | int | 分页（预置 4 条） |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "list": [
      { "user_id": 1, "username": "reviewer_a", "display_name": "张审核", "role": "reviewer", "status": "active", "created_at": "2026-12-21 09:00:00" },
      { "user_id": 2, "username": "reviewer_b", "display_name": "李复核", "role": "reviewer", "status": "active", "created_at": "2026-12-21 09:00:00" },
      { "user_id": 3, "username": "strategist_a", "display_name": "王策略", "role": "strategist", "status": "active", "created_at": "2026-12-21 09:00:00" },
      { "user_id": 4, "username": "admin_a", "display_name": "赵管理", "role": "admin", "status": "active", "created_at": "2026-12-21 09:00:00" }
    ],
    "total": 4,
    "page": 1,
    "page_size": 20
  },
  "request_id": "req_20261221180300_a1b2c3"
}
```

- **错误码**：通用码（`30201` 非管理员）
- **处理步骤**：① 鉴权 + 角色校验；② 查询 `users`（`id, username, display_name, role, status, created_at`，按 `id ASC`）；③ 返回。只读；不返回 `password_hash` / `token_version`。
- **并发 / 幂等**：只读；不提供账号启停写接口（PRD 7.7 只读）。

### API-37 系统运行参数 `GET /api/system/params`

- **允许角色**：`admin`
- **用途 / 对应页面**：系统与账号配置页下半区 7 张只读参数卡片（UI 4.7）
- **Path / Query 参数**：无；**请求体**：无

- **响应 `data`**

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `response_time_budget_ms` | int | 响应时限：3000（3 秒） |
| `feature_windows` | array\<string\> | 特征窗口时长：`["1h", "24h", "7d", "30d"]` |
| `merge_window_minutes` | int | 合并窗口：60（1 小时，左闭右开、以首条事件时间为起点固定不滑动） |
| `grey_default_days` | int | 灰名单默认有效期：30 自然日 |
| `graph_node_limit` | int | 关联图谱节点上限：20 |
| `audit_retention_days` | int | 审计留存：1095 自然日 |
| `fallback_policy` | object | `{ fail_open_events: ["login", "coupon_receive", "order_create"], fail_closed_events: ["order_pay", "after_sale_apply"] }` |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "response_time_budget_ms": 3000,
    "feature_windows": ["1h", "24h", "7d", "30d"],
    "merge_window_minutes": 60,
    "grey_default_days": 30,
    "graph_node_limit": 20,
    "audit_retention_days": 1095,
    "fallback_policy": {
      "fail_open_events": ["login", "coupon_receive", "order_create"],
      "fail_closed_events": ["order_pay", "after_sale_apply"]
    }
  },
  "request_id": "req_20261221180400_a1b2c3"
}
```

- **错误码**：通用码
- **处理步骤**：① 鉴权 + 角色校验；② 读取配置常量（`core/config.py`）组装返回；③ 返回。只读。
- **并发 / 幂等**：只读。

---

## 12. UI 4.1–4.7 页面动作 ↔ 接口覆盖自检表

| 页面 / 区域 | 筛选 / 按钮 / 弹窗动作 | 对应接口 |
| --- | --- | --- |
| 登录页（UI 4.1） | 登录提交、按角色跳转、顶部用户名显示、登出 | `API-01`、`API-03`、`API-02` |
| 全局（路由守卫） | 未登录 / 令牌失效跳登录；越权跳 `/403`；`round_no` 变更提示刷新 | 通用码 `30101` / `30102` / `30201`、`40001` |
| 态势大盘 · 业务态势（UI 4.2） | 时间跨度 `today/7d/30d`、刷新、自动轮询（5/10/30 秒）、5 张指标卡、趋势图、等级分布、规则 TOP 10、实时滚屏 | `API-17` |
| 态势大盘 · 降级监控（UI 4.2） | 降级放行次数卡片、事件编号搜索、异常原因筛选、兜底动作筛选、查询 / 重置、分页 | `API-18` |
| 大盘交互（UI 4.2） | 待审案件数卡片点击（仅 `reviewer`）→ 工作台待审视图；降级明细「关联案件」点击（仅 `reviewer`）→ 工作台 | `API-05`（`quick_view=pending`）、`API-18`（返回 `case_no`） |
| 审核工作台 · 左栏（UI 4.3） | 快捷视图 4 项（待审 / 我审核中 / 已处置·自动拦截 / 全部含已归档）、关键字、案件状态多选、来源、风险等级、事件类型、触发时间范围、重置、紧凑分页 | `API-05` |
| 审核工作台 · 中栏（UI 4.3） | 选中案件加载详情（画像、事件列表、逐事件证据切换、单据摘要、特征快照与命中规则、规则快照、一跳图谱、图谱放大、恢复结果、待确认批次、动作轨迹） | `API-06` |
| 审核工作台 · 右栏（UI 4.3） | 开始审核（认领）、释放回待审、提交处置（放行 / 拦截 / 拦截并拉黑 + 主体勾选 + 原因）、重开复核、改判（放行 / 维持拦截）、恢复结果卡片查看、改判中断重试续办、手动归档 | `API-08`、`API-09`、`API-10`、`API-11`、`API-12`（重试即续办）、`API-06`（查看结果）、`API-14` |
| 审核工作台 · 弹窗（UI 4.3） | 查看案件审计轨迹抽屉、查看当时规则快照弹窗、黑名单处理确认弹窗（自动弹出 / 经待确认批次重新打开提交） | `API-07`、`API-06`（`rule_snapshot`）、`API-06` + `API-13` |
| 策略与规则配置 · 规则集（UI 4.4） | 阈值卡片展示、编辑阈值弹窗、规则列表搜索（编码 / 名称）、适用事件筛选、状态筛选、重置、分页、新增规则、启停开关（原因 + 验证方式）、编辑跳转 | `API-25`、`API-26`、`API-19`、`API-21`、`API-23`、`API-20` |
| 规则编辑子页（UI 4.4） | 加载详情、条件构建器（≤ 2 组、每组 ≤ 5 条、总计 ≤ 10 条、14 特征、白名单操作符）、保存（乐观锁）、冲突弹窗（保留当前 / 重新加载）、变更留痕时间线、未保存离开提醒（前端本地） | `API-20`、`API-22`（`40006` 后重拉 `API-20`）、`API-24` |
| 策略与规则配置 · 多维名单库（UI 4.4） | 类型 / 维度 / 生效状态 / 主体值筛选、重置、分页、新增名单、编辑名单弹窗、移出名单确认弹窗、下载模板、批量导入（整批校验反馈） | `API-27`、`API-28`、`API-29`、`API-30`、`API-32`、`API-31` |
| 事件仿真测试（UI 4.5） | 手动填写特征 / 引用历史样本切换、样本选择器、事件基本信息、14 特征表单、模拟异常开关（超时 / 异常）、运行仿真检测、6 步链路展示、异常演练结果 | `API-16`、`API-15` |
| 审计日志中心（UI 4.6） | 操作类型 9 类筛选、操作人、对象编号、时间范围、查询 / 重置、分页、查看详情弹窗、只读提示 | `API-33`、`API-34`；完整性核验 `API-35` |
| 系统与账号配置（UI 4.7） | 预置账号只读列表、7 张运行参数只读卡片 | `API-36`、`API-37` |
| 造数脚本（`scripts/simulate_events.py`） | 登录取令牌、写入五类事件（含历史基准事件、演示场景、`simulate_fault` 演练、`--fixture demo`） | `API-01`、`API-04` |
| 效果验证脚本（`scripts/eval_metrics.py`） | 读固定特征快照 JSON 进程内直调 `evaluate`，不调用任何 HTTP 接口 | —（无接口） |

---

*文档结束。*
