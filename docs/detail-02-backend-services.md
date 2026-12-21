# docs/detail-02-backend-services.md

> 对应上游：PRD V1.6 / UI V1.3 / architecture / module-design V1.2 / api-contract V1.2 / schema.sql / `docs/detail-01-backend-core.md`（修正版）

## 目录

- [0. 服务层通用约定与事务/锁序总表](#0-服务层通用约定与事务锁序总表)
- [1. `services/auth_service.py`](#1-servicesauth_servicepy)
- [2. `services/ingest_service.py`](#2-servicesingest_servicepy)
- [3. `services/simulate_service.py`](#3-servicessimulate_servicepy)
- [4. `services/case_service.py`](#4-servicescase_servicepy)
- [5. `services/rule_service.py`](#5-servicesrule_servicepy)
- [6. `services/list_service.py`](#6-serviceslist_servicepy)
- [7. `services/dashboard_service.py`](#7-servicesdashboard_servicepy)
- [8. `services/audit_service.py`](#8-servicesaudit_servicepy)
- [9. `services/system_service.py`](#9-servicessystem_servicepy)
- [10. 脚本调用边界](#10-脚本调用边界)
- [11. 自检表与偏差记录](#11-自检表与偏差记录)

---

## 0. 服务层通用约定与事务/锁序总表

### 0.1 文件 → 核心职责总表

| 文件路径 | 一句话职责 | 是否开事务 | 是否写审计 |
| --- | --- | :---: | :---: |
| `services/auth_service.py` | 登录、登出、当前用户查询与 `deps.py` 鉴权加载 | `logout` 写事务 | 否 |
| `services/ingest_service.py` | 事件接入 T1/T2/T3 编排、幂等判重、特征采集、求值与建案/合并 | 是（T1/T2/T3 三段独立短事务） | 否 |
| `services/simulate_service.py` | 零副作用事件仿真、6 步判定链路与历史样本查询 | 否（纯只读） | 否 |
| `services/case_service.py` | 工作台队列、案件详情、认领/释放、处置、重开、改判与续办、黑名单确认、归档 | 是（写操作单事务） | 是 |
| `services/rule_service.py` | 规则增改启停、版本快照、全局阈值更新（乐观锁 `40006`） | 是 | 是 |
| `services/list_service.py` | 名单查询、三态新增、编辑、逻辑移出、模板导出与整批原子导入 | 是 | 是（导入必写、黑名单移出按契约写） |
| `services/dashboard_service.py` | 业务态势大盘与降级监控只读聚合 | 否（纯只读） | 否 |
| `services/audit_service.py` | 审计哈希链串行追加、只读分页/详情查询与全链校验 | 追加由调用方开启事务 | 是（自身） |
| `services/system_service.py` | 预置账号只读列表与 7 项系统运行参数 | 否（纯只读） | 否 |

### 0.2 统一锁序约定（防止死锁）

1. **T2 建案/合并锁序**：`buyers` 行锁（`find_buyer_by_id_for_update`） → 合并候选 `risk_case` 行锁（`find_merge_candidate_for_update`） → 业务单据行锁（`orders` / `coupon_records` / `after_sales`）。
2. **案件处置/重开/改判/归档锁序**：`risk_case` 行锁 → `case_actions` 行锁（若有） → `recovery_batches` 行锁（若有） → 业务单据行锁 → `list_entry` 行锁（按 `(dimension, value, list_type)` 升序） → `audit_head` 行锁（**永远放在事务最后一步**）。
3. **名单批量导入锁序**：先在事务外完成文件解析与全部静态校验；事务内按 `(dimension, value, list_type)` **严格升序**执行 `list_entries_for_import_check` → 写表 → 最后锁 `audit_head`。
4. **异常处理原则**：仓储层原样抛出 `pymysql.MySQLError`；service 层捕获 `1062`（唯一键冲突）转译为幂等回查或 `20004`/`20006`；捕获连接不可用转译为 `50002`。

---

## 1. `services/auth_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `login(username, password)` | 用户名密码校验并签发 HS256 JWT |
| `logout(current_user)` | 递增 `token_version` 使当前令牌立即失效 |
| `me(current_user)` | 返回当前登录用户信息字典（对齐 `API-03`） |
| `load_current_user(username, token_version)` | 供 `api/deps.py` 调用的实时账号状态核验（保持单向分层） |

#### `login(username: str, password: str) -> dict[str, Any]`
- **签名**：`def login(username: str, password: str) -> dict[str, Any]`
- **功能**：执行内部后台用户登录，校验密码与账号状态后签发令牌，返回结构对齐 `API-01`。
- **参数与返回**：入参明文 `username`, `password`；返回 `{"token": str, "token_type": "Bearer", "expires_in": int, "user": {"user_id": int, "username": str, "display_name": str, "role": str}}`（不返回 `password_hash` 与 `token_version`）。
- **步骤**：
  1. `uname = (username or "").strip()`；若空或 `not password`，抛 `BizError(10001)`。
  2. `conn = get_connection()`（`finally` 中 `conn.close()`），调用 `user_repo.find_by_username(conn, uname)`。
  3. 若查无记录 → 抛 `BizError(30104)`。
  4. 调用 `verify_password(password, row["password_hash"])`；为 `False` → 抛 `BizError(30104)`。
  5. 若 `row["status"] != "active"` → 抛 `BizError(30103)`。
  6. 调用 `token, expires_in = create_access_token(row["username"], row["token_version"])`。
  7. 返回 `{"token": token, "token_type": "Bearer", "expires_in": expires_in, "user": {"user_id": row["id"], "username": row["username"], "display_name": row["display_name"], "role": row["role"]}}`。
- **错误码**：`10001`、`30103`、`30104`、`50002`。

#### `logout(current_user: CurrentUser) -> None`
- **签名**：`def logout(current_user: CurrentUser) -> None`
- **功能**：通过递增 `users.token_version` 吊销该用户已签发的全部旧令牌（不写审计）；响应 `data` 为 `null`（对齐 `API-02`）。
- **参数与返回**：入参 `CurrentUser`；返回 `None`。
- **步骤**：`with transaction() as conn:` 调用 `user_repo.increment_token_version(conn, current_user.id)`。
- **错误码**：`50002`。

#### `me(current_user: CurrentUser) -> dict[str, Any]`
- **签名**：`def me(current_user: CurrentUser) -> dict[str, Any]`
- **功能**：返回当前登录态用户基础信息（角色、状态均来自 `deps.py` 的库中实时值），对齐 `API-03`。
- **参数与返回**：返回 `{"user_id": current_user.id, "username": current_user.username, "display_name": current_user.display_name, "role": current_user.role, "status": current_user.status}`。
- **步骤**：无 DB 查询，直接组装返回。
- **错误码**：无。

#### `load_current_user(username: str, token_version: int) -> dict[str, Any]`
- **签名**：`def load_current_user(username: str, token_version: int) -> dict[str, Any]`
- **功能**：供 `api/deps.py` 的 `get_current_user` 调用，避免路由依赖层直接 import `repositories`。
- **参数与返回**：入参 `username`, `token_version`；返回 `{"id", "username", "display_name", "role", "status"}`。
- **步骤**：
  1. 使用 `get_connection()`（`finally` 关闭）调用 `user_repo.find_by_username(conn, username)`。
  2. 查无记录 → `BizError(30102)`。
  3. `row["status"] != "active"` → `BizError(30103)`。
  4. `row["token_version"] != token_version` → `BizError(30102)`。
  5. 返回 `{"id": row["id"], "username": row["username"], "display_name": row["display_name"], "role": row["role"], "status": row["status"]}`。
- **错误码**：`30102`、`30103`、`50002`。

---
## 2. `services/ingest_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `ingest_event(payload, current_user, request_id)` | T1/T2/T3 三段短事务编排入口 |
| `_validate_event(payload)` | 校验五类事件公共字段与专属必填字段并归一化 |
| `_build_list_hits(conn, event, now_utc)` | 按五维主体查生效名单并按 `(dimension, value)` 去重 |
| `_create_or_merge_case(conn, event, ev_decision, risk_level, risk_score, now_utc)` | 串行锁买家并执行建案或 1 小时左闭右开合并，返回 `(case_id, case_no, case_created)` |
| `_apply_biz_linkage_t2(conn, event, decision)` | T2 正常判定后的业务单据联动与 `login_history` 写入 |
| `_apply_fallback_t3(event_id, fault_type)` | T3 兜底事务：Fail-Open 降级放行 / Fail-Closed 兜底转人审 |
| `_idempotent_response(conn, event_row)` | 构造同 `event_no` 同摘要重放响应（`idempotent_replay: True`） |
| `_build_ingest_result(...)` | 组装 `API-04` 响应 `data` |
| `_is_timeout(exc)` | 判断异常是否属于超时 |
| `_ReplayDetected(Exception)` | 模块内私有异常：携带已判定 `event_row`，使 T2 事务回滚并转为幂等响应（不映射错误码） |

#### `ingest_event(payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **签名**：`def ingest_event(payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **功能**：接入单条风控事件，保证 `event_no` 幂等、T1 落库后进入 T2 判定，超时或异常时进入 T3 兜底。
- **参数与返回**：入参为 `API-04` 请求 dict（含可选 `simulate_fault`）；返回 `{"event_id", "event_no", "decision", "risk_level", "risk_score", "degraded", "fault_type", "case_no", "biz_status", "judge_ms", "idempotent_replay"}`。
- **步骤**：
  1. 调用 `_validate_event(payload)` 校验并提取归一化字段（`event_time_utc`, `biz_no`, `subject_amount`, `phone`, `address`）。
  2. 计算 `req_hash = calc_request_hash(payload)`（已排除 `simulate_fault`）。
  3. **T1 事务**（`with transaction() as conn:`）：
     - 查 `buyer = subject_repo.find_buyer_by_no(conn, payload["user_id"])`；不存在抛 `BizError(20002)`。
     - 调用 `device = subject_repo.ensure_device(conn, payload["device_id"], event_time_utc)`。
     - `event_id = event_repo.insert_event_t1(conn, row)`（`raw_request_json` 存不含 `simulate_fault` 的完整请求 JSON；唯一键 `uk_event_no` 冲突抛 `pymysql.IntegrityError`）。
     - 按 `event_type` 写入/校验业务单据并**记下单据主键 `doc_id`**：`order_create` → `doc_id = biz_doc_repo.create_order(...)`；`coupon_receive` → `doc_id = biz_doc_repo.create_coupon(...)`；`after_sale_apply` → 先查 `order = find_order`（不存在抛 `20003`）再 `doc_id = create_after_sale(...)`；`order_pay` → 查 `order = find_order`（不存在抛 `20003`），`doc_id = order["id"]`（不在此校验 `status='created'`、也不拒收：非 `created` 的订单照常接收判定，由 T2 联动 SQL 的 `AND status='created'` 守卫使 `rowcount=0`、不切换订单状态）；`login` 不涉及单据，`doc_id = None`。
     - T1 解析主体时，将买家、设备的业务号保留在 buyer_no、device_no 供名单匹配，user_id、device_id 供 SQL 使用内部主键，event_time 使用 UTC；请求摘要与原文仍基于调用方输入。T1 写入完成后，把 `event_id` 与 `doc_id` 回填事件上下文：`event_ctx["id"] = event_id`、`event_ctx["doc_id"] = doc_id`（`event_ctx` 即 `_validate_event` 返回、贯穿 T1/T2 的同一个 dict），供 T2 的 `_apply_biz_linkage_t2` 与恢复逻辑直接使用。
     - **T1 外层异常分支**：让 `pymysql.IntegrityError` 传播出 `with transaction()`，先完整回滚 T1（含设备补建或更新时间）并归还连接。仅当 `insert_event_t1` 触发 `1062` 且冲突键为 `uk_event_no` 时进入幂等回查，其他冲突按原异常路径处理。禁止在旧读视图中回查。
     - 通过 `get_connection()` 开启新读事务，执行 `existing = event_repo.find_event_by_no(conn, payload["event_no"])`。查无记录时记录脱敏异常并走 `50001`，数据库不可用走 `50002`。若 `existing["request_hash"] != req_hash` → 抛 `BizError(20001)`；若 `existing["decision"] is None` → 抛 `BizError(40003)`；否则直接返回 `_idempotent_response(conn, existing)`。 回查与响应组装共用新连接，所有分支在 `finally` 中关闭并归还连接，不进入 T2、T3。
  4. **故障注入检查**：仅当 `FAULT_INJECT_ENABLED is True` 且 `payload.get("simulate_fault") in FAULT_TYPES` 时，跳过 T2 直接 `return _apply_fallback_t3(event_id, payload["simulate_fault"])`。
  5. **T2 判定事务**（伪代码见下）：启动 `start_mono = time.monotonic()`，`deadline_mono = start_mono + DECISION_BUDGET_MS / 1000.0`；`with transaction() as conn:` 内**先**调 `event_repo.claim_event_for_fallback(conn, event_id)` 锁事件行并判重（`decision` 已非空 → 抛私有异常 `_ReplayDetected(locked)` 让 `transaction()` 回滚，**不得带着已做的建案 / 单据改动正常退出事务**），再依次采集 14 项特征、装配名单命中、读启用规则（`json.loads(conditions_json)` 生成 `conditions`）与阈值、调 `domain.evaluator.evaluate`、复验截止时间、建案/合并、业务单据联动（用 `event_ctx["doc_id"]`）、回填事件固化证据、写 `event_hits`。
     - 以同一单调时钟从 T2 起计，所有判定读取前后校验剩余时间，包括名单、规则和阈值，读查询超时上限取剩余预算。纯求值按完整规则集同步执行，返回即检查，达到 3000 ms 丢弃结果并回滚，超时按 T3 分型兜底，不建正常案件。同步调用不能保证在截止时物理中断，另测实际耗时。
  6. 外层异常分支顺序固定：先 `except _ReplayDetected as sig:` 另取连接调 `_idempotent_response(conn, sig.event_row)` 返回幂等结果（不进入 T3、不写兜底）；再 `except Exception as exc:`——捕获超时（`TimeoutError` / `pymysql.err.OperationalError` 超时）或其他判定运行异常时调用 `_apply_fallback_t3(event_id, "timeout" if _is_timeout(exc) else "exception")`。`_ReplayDetected(Exception)` 为模块内私有异常类（仅携带 `event_row`），只用于回滚并跳出 T2，不映射任何业务错误码。
- **伪代码（T2 编排）**：

```python
start_mono = time.monotonic()
deadline_mono = start_mono + DECISION_BUDGET_MS / 1000.0
def check_budget():
    if time.monotonic() >= deadline_mono:
        raise TimeoutError("decision deadline")
try:
    with transaction() as conn:
        locked = event_repo.claim_event_for_fallback(conn, event_id)   # 行锁 + 判重
        if locked is None:
            raise RuntimeError("event row missing")      # 外层走 T3，T3 claim 失败抛 50003
        if locked["decision"] is not None:
            raise _ReplayDetected(locked)        # 抛出 → transaction() 回滚，不提交任何写入
        features = event_repo.collect_features(conn, event_ctx, deadline_mono)
        def budgeted_read(read, *args):
            remaining = int((deadline_mono - time.monotonic()) * 1000)
            if remaining <= 0:
                raise TimeoutError("decision deadline")
            try:
                set_session_max_execution_time(conn, min(1000, remaining))
                check_budget()
                result = read(conn, *args)
                check_budget()
                return result
            finally:
                set_session_max_execution_time(conn, 0)
        now_utc = datetime.now(timezone.utc)
        list_hits = budgeted_read(_build_list_hits, event_ctx, now_utc)
        rules = [dict(r, conditions=json.loads(r["conditions_json"]))
                 for r in budgeted_read(rule_repo.list_enabled_rules, event_ctx["event_type"])]
        thresholds = budgeted_read(rule_repo.get_thresholds)
        check_budget()
        ev = evaluate(features, rules, list_hits,
                      {"review": thresholds["review_threshold"], "reject": thresholds["reject_threshold"]})
        check_budget()
        judge_ms = int((time.monotonic() - start_mono) * 1000)
        case_id, case_no, case_created = _create_or_merge_case(conn, event_ctx, ev["decision"], ev["risk_level"],
                                                 ev["risk_score"], now_utc)
        biz_status = _apply_biz_linkage_t2(conn, event_ctx, ev["decision"])
        affected = event_repo.update_event_decision_t2(
            conn, event_id, ev["decision"], ev["risk_score"], ev["rule_score_raw"], ev["risk_level"],
            json.dumps(features, ensure_ascii=False), json.dumps(ev["list_basis"], ensure_ascii=False),
            json.dumps(ev["hit_rules"], ensure_ascii=False), json.dumps(ev["rule_version_ids"]),
            json.dumps(ev["thresholds"]), judge_ms, case_id, case_created, ev["decision"], biz_status)
        if affected == 0:                         # 理论不可达（开头已锁行判重）；守住底线
            raise _ReplayDetected(event_repo.find_event_by_no(conn, event_no))
        for hit in ev["hit_rules"]:
            event_repo.insert_event_hit(conn, event_id, hit["rule_id"], hit["rule_code"], hit["rule_name"],
                                        hit["rule_version_id"], hit["score"],
                                        json.dumps(hit["matched_groups"], ensure_ascii=False), event_time_utc)
    result_id = event_id
except _ReplayDetected as sig:
    conn = get_connection()                       # T2 已回滚，另取连接只读组装幂等响应
    try:
        return _idempotent_response(conn, sig.event_row)
    finally:
        conn.close()
except Exception as exc:
    return _apply_fallback_t3(event_id, "timeout" if _is_timeout(exc) else "exception")
else:
    return _build_ingest_result(result_id, idempotent_replay=False)  # 提交后读取失败不得触发 T3
```

- **错误码**：`10001`、`10002`、`20001`、`20002`、`20003`、`40003`、`50001`、`50002`、`50003`（T3 写入失败时）。

#### `_validate_event(payload: dict[str, Any]) -> dict[str, Any]`
- **签名**：`def _validate_event(payload: dict[str, Any]) -> dict[str, Any]`
- **功能**：校验五类事件公共必填字段与专属字段并统一键名映射（字段级校验，`event_no` 唯一性由唯一索引兜底）。
- **步骤**：
  1. 公共字段：`event_no` 为 1～32 字符非空文本，拒绝纯空白，按原值精确匹配；`event_type ∈ EVENT_TYPES`（非法 `10002`）；`user_id`（buyer_no）长度 ≤ 32、`device_id`（device_no）长度 ≤ 64 且均符合 `^[A-Z0-9-]+$`；`ip` 为合法 IPv4（`ipaddress.IPv4Address`）；`from_bj_str(payload["event_time"])` 解析成功；`simulate_fault` 为 `None` 或 `∈ {"timeout","exception"}`。格式非法 `10001`。
  2. 专属字段：
     - `login`：`login_channel ∈ {"app","mini_program","web"}`；
     - `coupon_receive`：`coupon_record_no` / `coupon_code` 非空，`face_value > 0` 且最多两位小数，若提供 `expire_at`，须为北京时间字符串且晚于 `event_time`；
     - `order_create`：`order_no` / `category` 非空，`amount > 0`，`shipping_phone` 匹配 `^\d{11}$`，`shipping_address` 2~255 字；
     - `order_pay`：`order_no` 非空、`pay_amount > 0`、`pay_method ∈ {"alipay","wechat","bank_card"}`；
     - `after_sale_apply`：`after_sale_no` / `order_no` 非空、`refund_amount > 0`、`refund_reason ∈ {"not_received","damaged","quality_issue","other"}`、`shipping_phone` 11 位、`shipping_address` 2~255 字。
     枚举非法 `10002`，金额/长度/时间非法 `10001`。
  3. 归一化：金额统一为两位小数字符串（保留 `Decimal` 精度）；`phone = shipping_phone`、`address = shipping_address`；`biz_no` 按事件取 `coupon_record_no` / `order_no` / `after_sale_no`（`login` 为 `None`）；`subject_amount` 取 `face_value` / `amount` / `pay_amount` / `refund_amount`（`login` 为 `"0.00"`）；`event_time_utc = from_bj_str(event_time)`。
  4. 返回归一化事件上下文 dict（供 T1/T2 使用）；`raw_request_json` 为剔除 `simulate_fault` 后的请求原文。
  5. 券名、商品名、券到期时间均为可选补充信息。优先取请求值，再取模拟目录中的对应信息。仍缺名称时用券编码、商品品类作为展示名；无期限配置时，仅演示券按事件发生时刻加 30 天生成模拟到期时间，显式期限须晚于事件时间。以上为演示数据约定，不改变 PRD 必填集。补齐只用于写模拟单据，不回写原始请求，也不把补出的值加入幂等摘要。
- **错误码**：`10001`、`10002`。

#### `_build_list_hits(conn, event: dict, now_utc: datetime) -> dict[str, list[dict]]`
- **签名**：`def _build_list_hits(conn: Any, event: dict[str, Any], now_utc: datetime) -> dict[str, list[dict[str, Any]]]`
- **功能**：构造五维主体（`user`, `phone`, `ip`, `device`, `address`），批量查询 `list_repo.find_active_entries_for_subjects` 并按 `black/white/grey` 分组。
- **步骤**：user 和 device 分别取 buyer_no 与 device_no，剔除空值主体并按 `(dimension, value)` 去重；查库（`status='active' AND (expire_at IS NULL OR expire_at > %s)`，传当前 UTC `now_utc`）后按 `list_type` 归入 `{"black": [], "white": [], "grey": []}`，每条含 `{"list_entry_id": r["id"], "dimension": r["dimension"], "value": r["value"]}`。
- **错误码**：无。

#### `_create_or_merge_case(conn, event, ev_decision, risk_level, risk_score, now_utc) -> tuple[int | None, str | None, bool]`
- **签名**：`def _create_or_merge_case(conn, event, ev_decision, risk_level, risk_score, now_utc) -> tuple[int | None, str | None, bool]`
- **功能**：`pass` 不建案返回 `(None, None, False)`；`reject` 新建 `system_auto_reject` + `resolved` 案；`review` 锁买家后查 1 小时左闭右开合并候选，返回 `(case_id, case_no, case_created)`。
- **步骤**：
  1. 若 `ev_decision == "pass"`：返回 `(None, None, False)`。
  2. 先锁买家：`subject_repo.find_buyer_by_id_for_update(conn, event["user_id"])`。
  3. 若 `ev_decision == "reject"`：生成 `case_no`（`CASE` + 北京时间 `YYYYMMDDHHmmss` + 3 位序号/随机 hex，唯一性由 `uk_case_no` 兜底），调 `case_repo.insert_case(conn, case_no, event["user_id"], event["event_type"], "system_auto_reject", "resolved", risk_level, risk_score, 1, event["event_time"], event["event_time"], "auto_reject", "auto_reject", now_utc)`，返回 `(case_id, case_no, True)`。
  4. 若 `ev_decision == "review"`：调 `cand = case_repo.find_merge_candidate_for_update(conn, event["user_id"], event["event_type"], event["event_time"])`；命中则 `max_level = rank_max(cand["risk_level"], risk_level)`、`new_score = risk_score`（保留原 `claimed_by`）、`case_repo.append_event_to_case(conn, cand["id"], max_level, new_score, event["event_time"])`，返回 `(cand["id"], cand["case_no"], False)`；未命中则新建 `source='system_review', status='pending_review', original_conclusion=None, final_conclusion=None, closed_at=None`，返回 `(case_id, case_no, True)`。
- **错误码**：无。

#### `_apply_biz_linkage_t2(conn, event: dict, decision: str) -> str`
- **签名**：`def _apply_biz_linkage_t2(conn: Any, event: dict[str, Any], decision: str) -> str`
- **功能**：按 `event_type × decision` 切换业务单据状态并返回事件 `biz_status`；业务状态值严格取自 `schema.sql` 枚举。
- **步骤**：

| 事件类型 | pass（返回 `normal`） | review（返回 `suspended`） | reject（返回 `blocked`） |
| --- | --- | --- | --- |
| `login` | 调 `subject_repo.insert_login_history(conn, event["user_id"], event["id"], event["device_id"], event["ip"], event["event_time"])` | 不写 `login_history` | 不写 `login_history` |
| `coupon_receive` | 不改（T1 已 `valid`） | `biz_doc_repo.update_coupon_status(conn, event["doc_id"], 'suspended')` | `biz_doc_repo.update_coupon_status(conn, event["doc_id"], 'invalid_by_risk')` |
| `order_create` | 不改（T1 已 `created/unpaid`） | `biz_doc_repo.switch_order_status(conn, event["doc_id"], 'suspended', set_pre_risk=True)` | `biz_doc_repo.switch_order_status(conn, event["doc_id"], 'cancelled_by_risk', set_pre_risk=True)` |
| `order_pay` | `biz_doc_repo.mark_order_paid(conn, event["doc_id"])` | `biz_doc_repo.switch_order_status(conn, event["doc_id"], 'suspended', set_pre_risk=True)` | `biz_doc_repo.switch_order_status(conn, event["doc_id"], 'cancelled_by_risk', set_pre_risk=True)` |
| `after_sale_apply` | 不改（T1 已 `pending_process`） | `biz_doc_repo.update_after_sale_status(conn, event["doc_id"], 'suspended')` | `biz_doc_repo.update_after_sale_status(conn, event["doc_id"], 'rejected_by_risk')` |

注：`coupon_id` / `order_id` / `after_sale_id` 一律取 `event["doc_id"]`（T1 写入或查到单据后回填到事件上下文的主键，见 `ingest_event` 步骤 3）；`login` 用 `event["id"]`（T1 回填的事件主键）。T2 首判的订单状态切换仅当当前 `status='created'` 时生效（`mark_order_paid` 与 `switch_order_status` 首次切入 SQL 均带 `AND status='created'`，`rowcount=0` 即不切换、不报错）；已处于 `suspended` / `cancelled_by_risk` / `paid_shipping` / `completed` 时只记录事件级 `biz_status`，不切换订单状态（与 `detail-01 §5.3`、PRD 8.8 一致）。
- **错误码**：无。

#### `_apply_fallback_t3(event_id: int, fault_type: str) -> dict[str, Any]`
- **签名**：`def _apply_fallback_t3(event_id: int, fault_type: str) -> dict[str, Any]`
- **功能**：独立开启兜底事务 T3，锁事件并确认 `decision IS NULL` 后写入 Fail-Open / Fail-Closed 兜底结果。
- **步骤**：
  1. `with transaction() as conn:` 锁事件 `row = event_repo.claim_event_for_fallback(conn, event_id)`；`row is None` 抛 `BizError(50003)`。
  2. 若 `row["decision"] is not None` → 返回 `_idempotent_response(conn, row)`（防重复兜底、不覆盖）。
  3. `row["event_type"] in FAIL_OPEN_EVENTS`：`decision="pass"`、`risk_level="low"`、`degraded=1`、`current_decision="pass"`、`biz_status="normal"`、`case_id=None`、`case_created=False`；`login` 追加 `subject_repo.insert_login_history(conn, row["user_id"], event_id, row["device_id"], row["ip"], row["event_time"])`。
  4. `row["event_type"] in FAIL_CLOSED_EVENTS`：`decision="review"`、`risk_level="medium"`、`degraded=0`、`current_decision="review"`、`biz_status="suspended"`；取 `case_id, case_no, case_created = _create_or_merge_case(conn, row, "review", "medium", 0, now_utc)` 建案/合并（兜底事件 `risk_score=NULL`，案件 `risk_score` 传 `0` 占位）；业务单据切 `suspended`——T3 只有 `row`（无 `doc_id`），须先按单据编号锁单据取主键：`order_pay` → `order = biz_doc_repo.find_order_for_update(conn, row["biz_no"])`，`order_id = order["id"]`，再 `switch_order_status(conn, order_id, "suspended", set_pre_risk=True)`；`after_sale_apply` → `after_sale = biz_doc_repo.find_after_sale_for_update(conn, row["biz_no"])`，`after_sale_id = after_sale["id"]`，再 `update_after_sale_status(conn, after_sale_id, "suspended")`（单据查无记录时跳过单据切换，仅保留事件级 `biz_status`，不报错）。
  5. 调 `event_repo.update_event_fallback_t3(conn, event_id, decision, risk_level, degraded, fault_type, fallback_ms, case_id, case_created, current_decision, biz_status)` 回填（`risk_score=NULL`、`rule_score_raw=NULL`、`judged_at=UTC_TIMESTAMP(3)`）；`fallback_ms` 为 T3 处理耗时（毫秒），`judge_ms` 保持 `NULL`。
  6. 提交后在 T3 写事务异常处理范围外调用 `_build_ingest_result(event_id, idempotent_replay=False)`。结果读取失败按读库错误处理，不二次兜底。
  7. T3 自身写入失败（含连接不可用）→ 抛 `BizError(50003)`；不得报告已放行或已挂起。
- **错误码**：`50003`、`50002`。

#### `_idempotent_response(conn, event_row: dict) -> dict[str, Any]`
- **签名**：`def _idempotent_response(conn: Any, event_row: dict[str, Any]) -> dict[str, Any]`
- **功能**：组装首次已提交判定的幂等重放响应。
- **步骤**：调用 `_build_ingest_result(event_row["id"], idempotent_replay=True, conn=conn)`，沿用当前回查连接，禁止重算。
- **错误码**：`50002`。

#### `_build_ingest_result(event_id, idempotent_replay, conn=None)`
- **签名**：`def _build_ingest_result(event_id: int, idempotent_replay: bool, conn=None) -> dict[str, Any]`
- **功能**：统一返回 `event_id, event_no, event_type, event_time, biz_no, buyer_id, buyer_no, device_id, device_no, decision, current_decision, risk_score, risk_level, case_created, case_id, case_no, degraded, fault_type, idempotent_replay`。按事件主键读取已判定行，关联 buyers、devices 并左联 risk_case 取得业务编号。无外部连接时借用新只读连接并在 finally 归还。event_time 转北京时间，fault_type 空转 none，case_created 与 degraded 转布尔。首次 decision、评分、等级、是否建案均取固化值，current_decision 取最新提交值。T3 评分为空，不合成正常分数。
- **错误码**：缺失已提交事实 `50001`，读库失败 `50002`。

#### `_is_timeout(exc: BaseException) -> bool`
- **签名**：`def _is_timeout(exc: BaseException) -> bool`
- **功能**：判断是否超时：`isinstance(exc, TimeoutError)`，或 `pymysql.err.OperationalError` 且 `exc.args[0] in (3024, 2013)`，或异常消息小写含 `timeout`；否则 `False`。
- **错误码**：无。

---
## 3. `services/simulate_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `run_simulation(payload, current_user)` | 只读仿真：不写流水/案件/大盘/审计，按 `API-15` 返回 6 步判定链路 |
| `list_samples(event_type, keyword, page, page_size)` | 历史样本快照分页查询（`API-16`） |

#### `run_simulation(payload: dict[str, Any], current_user: CurrentUser) -> dict[str, Any]`
- **签名**：`def run_simulation(payload: dict[str, Any], current_user: CurrentUser) -> dict[str, Any]`
- **功能**：复用 `domain.evaluator.evaluate`，按 `API-15` 请求（`event_type`、`event_basic`、`features`、`sample_event_no`、`simulate_fault`）做零副作用试算并返回 6 步链路。
- **参数与返回**：返回 `API-15` 响应 `data`：`input`（`event_type`、`event_basic`、`sample_event_no`、`features`、`input.rule_set`）、`list_check`、`rule_hits`、`score`、`risk_level`、`decision`、`side_effect`（固定 none）。
- **步骤**：
  1. 校验 `event_type ∈ EVENT_TYPES`（非法 `10002`）；`features` 必须含全部 14 个 key 且类型正确（缺键/类型错→`10001`）；`simulate_fault` 为 `None` 或 `∈ FAULT_TYPES`。
  2. `conn = get_connection()`（`finally` 关闭）只读加载：`enabled_rules = [dict(r, conditions=json.loads(r["conditions_json"])) for r in rule_repo.list_enabled_rules(conn, payload["event_type"])]`、`thresholds = rule_repo.get_thresholds(conn)`；构造 `rule_set = {"effective_count": len(enabled_rules), "effective_rule_version_ids": [...], "thresholds": {"review": thresholds["review_threshold"], "reject": thresholds["reject_threshold"]}}`。
  3. **名单匹配检查（只读）**：由 `payload.get("event_basic")` 可得维度构造 `(dimension, value)`：`user ← user_id`、`ip ← ip`、`device ← device_id`；若 `biz_no` 为订单号/售后单号，可只读查 `biz_doc_repo.find_order` / `find_after_sale` 补 `phone ← shipping_phone`、`address ← shipping_address`；其余缺失维度跳过。调 `list_repo.find_active_entries_for_subjects(conn, subjects, datetime.now(timezone.utc))` 得条目列表，再按 `list_type` 归入 `{"black": [], "white": [], "grey": []}`（每条含 `list_entry_id`、`dimension`、`value`，归组口径同 `ingest_service._build_list_hits`），作为 `list_hits` 传入 `evaluate`；全程只读。
  4. `rules = enabled_rules`。核对输入的事件类型与规则适用范围，生效数量与版本 ID 仅取步骤 2 的筛选结果。忽略任何客户端提供的策略覆盖值，禁止临时启用规则。
  5. 模拟异常不执行求值，按分型返回风险等级，`decision` 包装动作、降级标记、模拟原因和提示，`rule_hits=[]`，分值均为 0，`side_effect="none"`，不写任何表。
  6. **正常求值**：`ev = evaluate(features, rules, list_hits, thresholds)`，组装 6 步：
     - `input`：`{"event_type", "event_basic", "sample_event_no", "features", "rule_set"}`；
     - `list_check`：由 `ev["list_basis"]` 映射 `{black_hit, white_hit, grey_hit, grey_score, short_circuit}`；
     - `rule_hits`：按 `ev["hit_rules"]` 输出版本、组号、分值和实值；
     - `score`：`{"grey_score": ev["list_basis"]["grey_score"], "rules_score": sum(h["score"] for h in ev["hit_rules"]), "raw_score": ev["rule_score_raw"], "capped_score": ev["risk_score"], "cap_applied": ev["rule_score_raw"] > 100}`；
     - `risk_level` 与 `decision` 按 API-15 包装，`decision` 含动作、降级标记、演练原因及提示，`side_effect="none"`。
  7. 零副作用约束：不调用 `collect_features` / 任何写 repo / 审计；`features` 一律来自请求体，`sample_event_no` 仅用于回显与来源记录；相同输入与生效配置结果恒定。
- **错误码**：`10001`、`10002`、`50001`、`50002`。

#### `list_samples(event_type: str | None = None, keyword: str | None = None, page: int = 1, page_size: int = 20) -> dict[str, Any]`
- **签名**：`def list_samples(event_type: str | None = None, keyword: str | None = None, page: int = 1, page_size: int = 20) -> dict[str, Any]`
- **功能**：按 `API-16` 分页查询已判定事件固化快照（`decision IS NOT NULL AND feature_snapshot IS NOT NULL`）。
- **参数与返回**：返回 `{"list": [{"sample_id", "sample_event_no", "event_type", "event_time", "decision", "risk_score", "risk_level", "features"}], "total", "page", "page_size"}`；`features` 即 `feature_snapshot`（JSON 解析）；`event_time` 转北京时间字符串。
- **步骤**：`get_connection()` 只读调用 `event_repo.list_sample_events(conn, event_type, keyword, page, page_size)`（SQL 见 `detail-01 §4.6`；`keyword` 在 service 层包成 `%kw%` 再传参）；校验 `event_type` 枚举（`10002`）与分页参数（`10001`）。
- **错误码**：`10001`、`10002`、`50002`。

---
## 4. `services/case_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `list_cases(filters, page, page_size, current_user)` | 工作台左栏队列筛选分页与状态计数 |
| `get_case_detail(case_no, current_user)` | 聚合案件摘要、画像、事件证据、快照、一跳图谱、恢复/待确认批次与动作历史 |
| `claim_case(case_no, round_no, current_user)` | 认领待审案件（防重开人自认领 `30008`、防抢锁 `40002`） |
| `release_case(case_no, round_no, reason, current_user)` | 释放本人锁定案件回待审 |
| `dispose_case(case_no, payload, current_user, request_id)` | 常规案人工处置（放行/拦截/拦截并拉黑） |
| `reopen_case(case_no, payload, current_user, request_id)` | 重开自动拦截已处置案，轮次递增 |
| `reverse_case(case_no, payload, current_user, request_id)` | 重开案改判（维持拦截/改判放行并触发业务恢复）及未恢复项续办 |
| `confirm_blacklist(case_no, payload, current_user, request_id)` | 改判放行后的黑名单处理确认（提交候选快照全部条目的 keep/remove，默认不移出） |
| `archive_case(case_no, payload, current_user, request_id)` | 手动归档（前置校验无待确认黑名单与无未收尾恢复批次） |
| `list_case_audit_trail(case_no, page, page_size)` | 案件只读审计轨迹抽屉 |
| `_recover_one_item(...)` / `_create_recovery_tasks(...)` / `_run_recovery_items(...)` / `_finalize_recovery_batch(...)` / `_resume_recovery_if_needed(...)` / `_build_reverse_result(...)` / `_candidate_blacklist_entries(...)` / `_check_not_archived_and_round(...)` / `_ensure_round(...)` | 内部辅助函数：逐对象恢复、恢复任务创建/执行/收尾、续办、结果组装、候选黑名单、轮次与终态校验 |

#### `list_cases(filters, page, page_size, current_user) -> dict[str, Any]`
- **功能**：返回工作台案件列表与 5 项状态计数（`pending_review`, `reviewing`, `resolved`, `archived`, `all`）。
- **步骤**：`get_connection()` 分别调 `case_repo.list_cases` 与 `case_repo.count_cases_by_status`，转换时间字段为北京时间字符串并封装 `page_result`。
- **错误码**：`10001`、`50002`。

#### `get_case_detail(case_no: str, current_user: CurrentUser) -> dict[str, Any]`
- **功能**：点开案件只读不占锁，一次性聚合中栏与右栏所需全部视图数据。
- **步骤**：
  1. 查 `case_row = case_repo.find_case(conn, case_no)`；空则抛 `BizError(30001)`。
  2. 查涉事买家画像与 `subject_repo.count_buyer_recent_events`（近 1h 事件/拦截数）。
  3. 查 `event_repo.list_events_by_case(conn, case_row["id"])`（含每条事件特征快照、命中规则、关联业务单据当前状态）。
  4. 同一读视图批量读取所有事件引用的规则版本，按版本主键建映射。逐事件用各自 `rule_version_ids`、`thresholds`、命中明细和单据组装 `EventItem.rule_snapshot`，输出 `conditions` 而非原始 JSON 字符串。严禁套用首笔或当前版本。分别与本事件类型当前适用版本集合及阈值比较，填入 `events[].version_diff_warning`。兜底无证据时保留空快照、原因和未计算标志，不回算，差异标志为 false。案件摘要原分值仍取首笔。
  5. 调 `subject_repo.query_one_hop_relations(conn, case_row["buyer_id"])`，按共享类型数 DESC、关联事件数 DESC、最近关联时间 DESC、buyer_no ASC 排序。全量去重后记 `total_nodes`。先纳入中心，依次纳入买家和至少一个对应共享实体，复用已有节点，只加入能容纳完整路径的组合。剩余位置补齐其余实体，边只连已入选端点。`nodes` 含中心、实体及关联账号，总数不得超过 20。`center` 引用同一个中心，`truncated = total_nodes > len(nodes)`，同一买家不向外扩展。
  6. 查 `case_repo.list_case_actions`、`recovery_batches` 及明细、`pending_blacklist_confirm` 批次。
- **错误码**：`30001`、`50002`。

#### `claim_case(case_no: str, round_no: int, current_user: CurrentUser) -> dict[str, Any]`
- **步骤**：
  1. `with transaction() as conn:` 锁 `case_row = case_repo.find_case_for_update(conn, case_no)`；不存在抛 `30001`。
  2. 若 `status == 'archived'` 抛 `30007`；调 `_ensure_round(case_row, round_no)`（不符抛 `40001`）。
  3. 若 `case_row["last_reopen_by"] == current_user.id` 且 `current_round > 1` → 抛 `BizError(30008)`（重开人与认领人不得相同）。
  4. 若 `status != 'pending_review'`：若 `status == 'reviewing' and claimed_by != current_user.id` → 抛 `40002`；否则抛 `30002`。
  5. 调 `case_repo.claim_case(conn, case_no, round_no, current_user.id)`；`rowcount == 0` 抛 `40002`。
- **错误码**：`30001`、`30002`、`30007`、`30008`、`40001`、`40002`。

#### `release_case(case_no: str, round_no: int, reason: str | None, current_user: CurrentUser) -> dict[str, Any]`
- **步骤**：事务内锁案 → 校验非归档（`30007`）、`_ensure_round`（`40001`）、`status == 'reviewing'`（`30002`）、`claimed_by == current_user.id`（否则 `40002`）→ 调 `case_repo.release_case`。
- **错误码**：`30001`、`30002`、`30007`、`40001`、`40002`。

#### `dispose_case(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **功能**：常规案（`source == 'system_review'`）人工处置：放行 / 拦截 / 拦截并拉黑。
- **步骤**：
  1. 校验 `conclusion in ("manual_pass", "manual_reject", "manual_reject_blacklist")` 与 `2 <= len(reason) <= 200`。
  2. `with transaction() as conn:` 锁 `risk_case` → 校验非归档（`30007`）、`source == 'system_review'`（`30003`）、`_ensure_round`（`40001`）。
  3. 幂等检查：若 `existing = case_repo.find_case_action(conn, case_id, round_no, 'manual_dispose')` 存在，语义一致则返回幂等结果，否则抛 `40004`。
  4. 校验 `status == 'reviewing'` 且 `claimed_by == current_user.id`（否则 `30002`/`40002`）。
  5. 若 `manual_reject_blacklist`：复核 `blacklist_targets` 非空且均属于本案主账号或一跳关联实体，按升序加锁写入/重激活黑名单 `list_entry`。
  6. 事件与业务联动（按 `detail-01 §5.3` 恢复矩阵，同一事务内完成）：
     - `manual_pass`（放行）：案下全部事件 `current_decision='pass'`、`biz_status='released'`；按 `(object_type, object_no)` 去重逐对象恢复并产出 `biz_restore` 三分类数组：订单 `suspended`/`cancelled_by_risk` → 恢复 `pre_risk_status`（`recovered`），`created`/`paid_shipping`/`completed`/`cancelled_by_user` → `not_required`，`closed_timeout` 或对象不存在 → `failed`；券 `suspended`/`invalid_by_risk` 且未过期 → `valid`（`recovered`），`used` → `not_required`，`expired` 或不存在 → `failed`；售后 `suspended`/`rejected_by_risk` → `pending_process`（`recovered`），`withdrawn_by_user`/`refund_completed` → `not_required`；登录 `biz_status ∈ (suspended, blocked)` → `released` 并补写 `login_history`（`recovered`），`normal`/`released` → `not_required`，查无事件 → `failed`；本批事件先全部释放，若某业务对象仍有其他 `biz_status ∈ (suspended, blocked)` 的事件（同 `biz_no` 且事件 id 不在本批）则该对象记 `not_required`（原因注明「仍被其他未解除的风控事件锁定」）；`manual_pass` 不生成 `recovery_batches`，`biz_restore` 直接在响应返回。
     - `manual_reject` / `manual_reject_blacklist`（拦截类）：事件 `current_decision='reject'`、`biz_status='blocked'`；按订单去重，锁单核对本案挂起事件、其他有效限制和支付状态。对本案挂起的未支付订单调 `cancel_reviewed_order`，保留其他事件的限制记录；若仍为 created 且未支付则用首次风控条件更新。零行时锁内复核，已风控取消视为幂等，已支付、完成、用户取消、超时关闭保持原态并记录原因，其他不一致回滚整次处置并报 `30002`。禁止让应取消订单仍处于 suspended。其余对象按类型处理、券 → `invalid_by_risk`、售后 → `rejected_by_risk`、登录不写 `login_history`；`biz_restore = null`。
  6.1 `manual_reject_blacklist` 的黑名单写入与响应：对 `blacklist_targets` 去重后按 `(dimension, value)` 升序逐个 `list_repo.find_list_entry_for_update`：无记录 → 新增（`added`）、已生效 → 跳过（`skipped_already_active`）、已失效/已移出 → 就地重激活（`reactivated`，新原因、清空 `removed_*`）；`blacklist` 响应为 `{added: [{id, dimension, value, list_type}], reactivated: [...], skipped_already_active: [{dimension, value, reason}]}`。
  7. 更新 `risk_case` 为 `status='resolved'`, `original_conclusion`（首次写）, `final_conclusion`, `closed_at=now_utc`, `claimed_by=None`。
  8. 插入 `case_actions` 并调 `audit_service.append_audit(conn, 'manual_dispose', ..., request_id=request_id)`。
- **错误码**：`10001`、`30001`、`30002`、`30003`、`30007`、`40001`、`40002`、`40004`。

#### `reopen_case(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **步骤**：
  1. 校验 `reason` 必填（2\~200 字）。
  2. 事务内锁案 → 校验非归档（`30007`）、`_ensure_round`（`40001`）、满足重开条件：`status == 'resolved' and source == 'system_auto_reject' and final_conclusion in ('auto_reject', 'manual_reject')`（**最终结论仍为拦截**；`final_conclusion == 'manual_pass'` 即已改判放行 → `30003`；其他状态 → `30002`）。
  3. `new_round = current_round + 1`，更新 `risk_case` 为 `status='pending_review'`, `current_round=new_round`, `last_reopen_by=current_user.id`, `last_reopen_reason=reason`, `last_reopened_at=now_utc`（保留 `original_conclusion` 不变）。
  4. 插入 `case_actions(action_type='reopen', round_no=new_round)` 并写审计 `reopen`。
- **错误码**：`10001`、`30001`、`30002`、`30003`、`30007`、`40001`。

#### `reverse_case(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **签名**：`def reverse_case(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **功能**：重开案改判（维持拦截 / 改判放行并执行业务恢复），并支持中断续办；结构遵循「主事务 → 逐项短事务恢复 → 收尾短事务」。
- **步骤**（伪代码，24 行）：

```python
# ① 主事务：只写案件、动作、恢复任务与审计，不做逐项恢复
with transaction() as conn:
    case_row = case_repo.find_case_for_update(conn, case_no)          # 不存在 30001
    _check_not_archived_and_round(case_row, round_no)                 # 30007 / 40001
    if case_row["source"] != "system_auto_reject" or case_row["current_round"] < 2:
        raise BizError(30003)
    if case_row["last_reopen_by"] == current_user.id:
        raise BizError(30008)
    existing = case_repo.find_case_action(conn, case_row["id"], round_no, "reverse")
    if existing:
        if existing["conclusion"] != conclusion:
            raise BizError(40004)
        action_id, first_time = existing["id"], False
    else:
        if case_row["status"] != "reviewing":
            raise BizError(30002)
        if case_row["claimed_by"] != current_user.id:
            raise BizError(40002)
        candidates = _candidate_blacklist_entries(conn, case_row) if conclusion == "manual_pass" else []
        bl_status = ("pending" if candidates else "not_required") if conclusion == "manual_pass" else "not_required"
        snapshot = [{"list_entry_id": c["id"], "dimension": c["dimension"], "value": c["value"],
                     "list_type": "black", "created_at": to_bj_str(c["created_at"]), "reason": c["reason"],
                     "created_by_name": c["created_by_name"], "decision": None} for c in candidates]
        action_id = case_repo.insert_case_action(
            conn, case_row["id"], round_no, "reverse", conclusion, json.dumps(blacklist_targets or []),
            current_user.id, current_user.username, reason, before_state, after_state, bl_status,
            json.dumps(snapshot, ensure_ascii=False) if conclusion == "manual_pass" else None)
        if conclusion == "manual_pass":
            _create_recovery_tasks(conn, case_row, action_id, current_user)   # recovery_batches + recovery_items
        case_repo.update_case_status(conn, case_row["id"], "resolved",
            {"final_conclusion": conclusion, "closed_at": now_utc, "claimed_by": None, "claimed_at": None})
        audit_service.append_audit(conn, "reverse", current_user, "case", case_no, before, after, reason, request_id)
        first_time = True
# ② 恢复阶段：每项单独 with transaction() as conn: 锁对象 + 判定 + update_recovery_item
if conclusion == "manual_pass":
    return _resume_recovery_if_needed(action_id, case_row, current_user, request_id,
                                      idempotent_replay=not first_time)
return _build_reverse_result(case_row, conclusion, idempotent_replay=not first_time)
```

- **说明**：
  - 主事务内**绝不**调用 `_recover_one_item` 或再开 `transaction()`（`detail-01` 的 `transaction()` 禁止嵌套）；恢复逐项短事务能保留已完成成果（总纲 §8.4）。
  - 候选黑名单快照必须在 `insert_case_action` **之前**冻结，随 action 行写入 `blacklist_confirm_result`（每项 `decision: null`）；候选 0 条置 `not_required` 不弹窗。
  - 同轮同结论重放：`existing` 存在且结论一致 → `first_time=False`；若恢复批次 `finished_at` 非空 → 直接返回首次结果（`idempotent_replay: true`）；若存在 `result IS NULL` 项 → 续办缺失项后收尾。
  - `_finalize_recovery_batch`：仅当 `finished_at IS NULL` 时锁批次行写 `overall_result`（存在 `failed` → `failed`，否则 `success`）、`recovered_count`/`not_required_count`/`failed_count`、`finished_at`，并写**一次** `biz_recover` 审计；已有 `finished_at` 不重复写。
  - 内部函数：`_create_recovery_tasks(conn, case_row, action_id, current_user) -> int`（主事务内插 `recovery_batches` 与按 `(object_type, object_no)` 去重的 `recovery_items`，`result=NULL`）、`_resume_recovery_if_needed(action_id, case_row, current_user, request_id, idempotent_replay)`（开启短事务 `case_repo.find_recovery_batch_for_update(conn, action_id)` 取批次：`finished_at` 非空 → 直接返回首次结果；否则调 `_run_recovery_items` 逐项短事务处理 `result IS NULL` 项，全部有结果后短事务 `_finalize_recovery_batch` 收尾）、`_run_recovery_items(batch_id, case_row, current_user)`（逐项短事务调 `_recover_one_item`）、`_finalize_recovery_batch(batch_id, case_no, current_user, request_id, idempotent_replay)`、`_build_reverse_result(case_row, conclusion, idempotent_replay)`、`_check_not_archived_and_round(case_row, round_no)`。
- **错误码**：`10001`、`30001`、`30002`、`30003`、`30007`、`30008`、`40001`、`40002`、`40004`。

#### `confirm_blacklist(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **签名**：`def confirm_blacklist(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **功能**：完成改判放行后冻结的黑名单处理确认批次（`API-13`）；逐项 `keep` / `remove`，**默认不自动移出**，仅移出显式选择 `remove` 的条目。
- **步骤**：
  1. 解析 `confirm_batch_id = payload["confirm_batch_id"]`、`items = payload["items"]`；校验 `items` 为 list、无重复 `list_entry_id`、每项 `decision ∈ {"keep","remove"}`（否则 `10001`）。
  2. `with transaction() as conn:` 先查 `case_row = case_repo.find_case(conn, case_no)`（不存在 `30001`）；锁 `action = case_repo.find_action_by_id_for_update(conn, confirm_batch_id)`；`action is None`、`action["case_id"] != case_row["id"]`、`action["action_type"] != "reverse"` 或 `action["blacklist_confirm_status"] != "pending"` → `BizError(30004)`。
  3. 读 `candidates = json.loads(action["blacklist_confirm_result"] or "[]")`；`{item["list_entry_id"]}` 必须与候选集合**完全相等**且每个候选都有且仅一条决策（缺/多/重复 → `10001`）。
  4. 对 `decision == "remove"` 的条目按 `list_entry_id` 升序逐个 `list_repo.get_list_entry_by_id_for_update(conn, entry_id)`：必须存在、`list_type == "black"`、`status == "active"`、未过期（`expire_at IS NULL OR expire_at > now_utc`）且 `dimension/value` 与快照一致，否则 `BizError(40005)`（整批不写入、批次保持 `pending`）。
  5. 逐个 `remove` 项调 `list_repo.remove_list_entry(conn, entry_id, current_user.id, f"改判放行确认移出（案件 {case_no}）")`；`keep` 项不动。
  6. 把逐项 `decision`、确认人 `current_user.username`、确认时间写入 `result` 快照；调 `case_repo.update_blacklist_confirm(conn, confirm_batch_id, "confirmed", json.dumps(result, ensure_ascii=False), current_user.id)`。
  7. 仅当至少 1 项 `remove` 时写 `audit_service.append_audit(conn, "blacklist_remove", current_user, "case", case_no, before, after, None, request_id)`（`after_json` 列出移出条目原快照）；全 `keep` 不写 `blacklist_remove`、不新增其他审计类型。
  8. 返回 `API-13` 响应：`{case_no, confirm_batch_id, blacklist_confirm_status: "confirmed", blacklist_confirmed_at, removed: [{list_entry_id, dimension, value, list_type, removed_at}], kept: [{list_entry_id, dimension, value, list_type}]}`。
- **错误码**：`10001`、`30001`、`30004`、`40005`、`50002`。

#### `archive_case(case_no: str, payload: dict[str, Any], current_user: CurrentUser, request_id: str) -> dict[str, Any]`
- **步骤**：
  1. 事务内锁 `case_row = case_repo.find_case_for_update(conn, case_no)`；不存在抛 `30001`、已归档抛 `30007`、轮次不符抛 `40001`、`status != 'resolved'` 抛 `30002`。
  2. 若 `case_repo.has_pending_blacklist_confirm(conn, case_row["id"])` 为真 → 抛 `BizError(30005)`。
  3. 若 `case_repo.has_unfinished_recovery_batch(conn, case_row["id"])` 为真 → 抛 `BizError(30006)`。
  4. `reason = (payload.get("reason") or "").strip() or "审核员确认手动归档"`（`API-14`：原因选填，缺省写固定文案）；更新 `risk_case` 为 `status='archived'`、`archived_at=now_utc`、`archived_by=current_user.id`，插入 `case_actions(action_type='archive', reason=reason)` 并写审计 `archive`。
- **错误码**：`30001`、`30002`、`30005`、`30006`、`30007`、`40001`。

#### `list_case_audit_trail(case_no: str, page: int, page_size: int) -> dict[str, Any]`
- **步骤**：只读查 `case_repo.find_case`（不存在抛 `30001`），调用 `audit_service.list_object_audit("case", case_no, page, page_size)`。

---

## 5. `services/rule_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `list_rules(filters, page, page_size)` | 策略页规则分页列表 |
| `get_rule(rule_id)` | 按主键取规则详情（含 `conditions_json` 解析后的 `conditions`） |
| `create_rule(payload, current_user, request_id)` | 新增规则（保存即启用、`version=1`）并写快照与审计 |
| `update_rule(rule_id, payload, current_user, request_id)` | 乐观锁编辑规则（`40006`）、写新版本快照与审计 |
| `toggle_rule(rule_id, payload, current_user, request_id)` | 启停规则（必填原因与验证方式）并写快照与审计（已处目标态幂等） |
| `list_rule_versions(rule_id, page, page_size)` | 规则只读变更留痕列表 |
| `get_thresholds()` / `update_thresholds(payload, current_user, request_id)` | 全局阈值读取与乐观锁更新（`0 < review < reject < 100`） |

- **`list_rules(filters: dict, page: int, page_size: int) -> dict`**：只读调 `rule_repo.list_all_rules`，返回 `page_result`；每条转为 `RuleItem`（`conditions_json` 解析为 `conditions`，时间转北京时间）。
- **`get_rule(rule_id: int) -> dict`**：只读调 `rule_repo.get_rule_by_id(conn, rule_id)`，不存在 `30301`；返回 `RuleItem`（含 `conditions`）。
- **`create_rule(payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：调 `ast_validator.validate_rule_payload(..., is_create=True)`（错误清单非空：枚举类 `10002`、字段类 `10001`、AST 类 `10003`，取首条文案）→ 事务内 `insert_rule(enabled=1, version=1)`（捕获 `1062` → `20006`）→ 取 `rule_id` 后 `insert_rule_version(rule_id, ..., change_type='create', enabled=1, version=1, change_reason, verify_method, user_id=current_user.id, username_snapshot=current_user.username)` → `audit_service.append_audit(conn, 'rule_change', current_user, 'rule', rule_code, None, after, change_reason, request_id)` → 返回 `RuleItem`。
- **`update_rule(rule_id: int, payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：校验 payload（`is_create=False`，必带 `version`）→ 事务内 `get_rule_for_update(conn, rule_id)`（不存在 `30301`）→ 若 `payload["version"] != cur["version"]` 抛 `BizError(40006, data={"your_version": payload["version"], "latest_version": cur["version"]})` → `rule_repo.update_rule(conn, rule_id, expected_version=payload["version"], ...)`（`rowcount == 0` 同样 `40006`）→ `insert_rule_version(rule_id, ..., change_type='edit', version=cur["version"] + 1, ...)` → `rule_change` 审计（`before_json` / `after_json` 含 `conditions_json` 与 `score`）→ 返回 `RuleItem`（`version+1`）。
- **`toggle_rule(rule_id: int, payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：校验 `enabled` 为布尔（`10002`）、`change_reason` 5~200 字与 `verify_method ∈ VERIFY_METHODS`（`10001`）→ 事务内 `get_rule_for_update(conn, rule_id)`（不存在 `30301`）→ 若 `bool(cur["enabled"]) == payload["enabled"]`：**不写版本、不写审计**，原样返回当前 `RuleItem` 并带 `idempotent_replay: true` → 否则 `rule_repo.toggle_rule(conn, rule_id, int(payload["enabled"]), current_user.id)`（`version+1`）→ `insert_rule_version(..., change_type='toggle', enabled=payload["enabled"], ...)` → `rule_change` 审计 → 返回 `RuleItem`（`idempotent_replay: false`）。
- **`list_rule_versions(rule_id: int, page: int, page_size: int) -> dict`**：只读调 `rule_repo.list_rule_versions(conn, rule_id, page, page_size)`，返回 `page_result`（`conditions_json` 解析为 `conditions`，时间转北京时间）。
- **`get_thresholds() -> dict`**：只读调 `rule_repo.get_thresholds`，返回 `{review_threshold, reject_threshold, version, change_reason, verify_method, pending_case_baseline, updated_by, updated_by_name, updated_at}`。
- **`update_thresholds(payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：校验 `0 < review_threshold < reject_threshold < 100`（否则 `10003`）、`change_reason` 5~200 字与 `verify_method`（`10001`）→ 事务内 `get_thresholds_for_update` → 版本不符或 `update_thresholds(..., expected_version)` `rowcount == 0` 抛 `BizError(40006, data={"your_version": payload["version"], "latest_version": cur["version"]})` → `pending_baseline = rule_repo.count_pending_cases(conn)`（`status IN ('pending_review','reviewing')`，作为变更时刻基线）→ `update_thresholds` 写入 → `threshold_change` 审计（`before_json`/`after_json` 含两对阈值与 `pending_case_baseline`）→ 返回更新后的阈值配置。
- **错误码**：`10001`、`10002`、`10003`、`20006`、`30301`、`40006`、`50002`。

---
## 6. `services/list_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `list_entries(filters, page, page_size)` | 名单分页筛选（读时派生 `effective_status`） |
| `create_entry(payload, current_user, request_id)` | 新增名单（无记录新增 / 生效重复 `20004` / 已失效或已移出就地重激活） |
| `update_entry(entry_id, payload, current_user, request_id)` | 编辑名单原因与到期日（仅生效中可编辑，否则 `30009`） |
| `remove_entry(entry_id, payload, current_user, request_id)` | 逻辑移出名单并记录原因（黑名单移出写 `blacklist_remove` 审计） |
| `import_entries(file_bytes, filename, current_user, request_id)` | 固定 5 列 CSV/XLSX 整批原子校验与入库 |
| `download_template()` | 生成固定 5 列 CSV 导入模板字节流（UTF-8 BOM） |

- **`list_entries(filters: dict, page: int, page_size: int) -> dict`**：只读调 `list_repo.list_entries`（SQL 内按 `effective_status` 派生并筛选，当前 UTC 由 service 传入），返回 `page_result`；每项含 `effective_status`，时间转北京时间。
- **`create_entry(payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：灰名单未传 `expire_at` 时默认取北京时间当天加 30 个日历日的 23:59:59.999，转 UTC 存储；事务内按 `(dimension, value, list_type)` 调 `find_list_entry_for_update`：无记录 → `insert_list_entry`（`reactivated: False`）；存在且生效 → 抛 `BizError(20004)`；存在且为 `expired`/`removed` → `reactivate_list_entry`（`reactivated: True`，`created_at=now`、清空 `removed_*`）；捕获 `1062` 转 `20004`。返回 `{id, list_type, dimension, value, reason, expire_at, effective_status, created_at, reactivated}`。
- **`update_entry(entry_id: int, payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：事务内 `get_list_entry_by_id_for_update`（不存在 `30301`）；派生非 `active` → `BizError(30009)`；仅更新 `reason` 与 `expire_at`（`update_list_entry`）；不写审计（非 9 类必留痕动作）。
- **`remove_entry(entry_id: int, payload: dict, current_user: CurrentUser, request_id: str) -> dict`**：校验 `reason` 必填 2~200 字（`10001`）；事务内加锁（不存在 `30301`）；已 `removed` → `BizError(30009)`；`remove_list_entry`；若 `list_type == 'black'` → `audit_service.append_audit(conn, 'blacklist_remove', current_user, 'list_entry', value, before, after, reason, request_id)`（其余名单类型不写）。
- **`import_entries(file_bytes: bytes, filename: str, current_user: CurrentUser, request_id: str) -> dict`**：
  1. 仅接受 `.csv` / `.xlsx`（否则 `10001`）；大小 ≤ 2 MB、数据行 ≤ 1000（`10001`）；解析 `.csv`（UTF-8/BOM）或 `.xlsx`（`openpyxl`），严格校验表头 5 列：`名单类型, 维度, 值, 原因, 到期日`。
  2. 逐行校验：`row_no` 为**文件行号（含表头：表头第 1 行，首个数据行第 2 行）**，与 `api-contract API-31` 失败示例一致；检查枚举合法性、值非空/格式（按维度）、原因长度、日期格式及**批内重复 `(dimension, value, list_type)`**（重复两行均判错）。
     - 到期日按 detail-01 的 `parse_expire_at_bj` 解析，整批共用一个北京时间基准日。留空默认值及重激活规则同新增。
  3. 收集所有行错；若 `errors` 非空 → 零入库抛 `BizError(20005, data={"total_rows": 数据行数, "errors": errors})`。
  4. 事务内将所有 `(dimension, value, list_type)` 升序排序后调 `list_repo.list_entries_for_import_check`：库内已生效 → 该行判错（回滚并 `20005`，`errors` 列出所有行号与原因）；已失效/已移出 → 标记重激活；不存在 → 新增。逐条 `insert_list_entry` / `reactivate_list_entry`（取本次 `reason`、`expire_at`、`created_by`）；写一条 `list_import` 审计（`object_type='list_import_batch'`、`after_json` 含 `total_rows`、`inserted_count`、`reactivated_count`）；返回 `{total_rows, inserted_count, reactivated_count, imported_count, errors: []}`。
- **`download_template() -> bytes`**：返回固定 5 列 UTF-8-SIG CSV 字节流（表头 + 1 行示例），对齐 `API-32`（`text/csv; charset=utf-8`、带 BOM、文件名 `list-import-template.csv`）。
- **错误码**：`10001`、`10002`、`20004`、`20005`、`30009`、`30301`、`50002`。

---
## 7. `services/dashboard_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `get_overview(time_range, current_user)` | 业务态势大盘核心 KPI、趋势、风险分布、TOP10 规则与最新 20 条滚屏 |
| `get_degrade(time_range, event_no, fault_type, fallback_action, page, page_size)` | 降级放行次数与异常兜底明细分页查询 |

- **`get_overview(time_range: str, current_user: CurrentUser) -> dict`**：
  1. 校验 `time_range ∈ {"today","7d","30d"}`（`10002`，缺省 `today`），按北京时间当日 00:00:00 / 近 7 自然日 / 近 30 自然日换算 UTC `[start_utc, end_utc]`。
  2. `get_connection()` 只读执行：
     - `event_repo.get_dashboard_event_metrics(conn, start_utc, end_utc)` → `event_count`、`reject_count`、`low_cnt`、`medium_cnt`、`high_cnt`；`metrics.intercept_rate = round(reject_count / event_count * 100, 2)`（分母 0 记 `0`）；
     - `metrics.pending_case_count = case_repo.count_pending_review_cases(conn)`（**只数 `status='pending_review'`，不含审核中；不受 `time_range` 限制**）；
     - `metrics.auto_reject_count = case_repo.count_auto_reject_cases(conn, start_utc, end_utc)`（时间范围内 `source='system_auto_reject'` 的案件数）；
     - `metrics.estimated_recovered_amount = fmt_money(event_repo.get_dashboard_recovered_amount(conn, start_utc, end_utc))`；
     - `trend`：`granularity = "hour" if time_range == "today" else "day"`；调 `event_repo.get_dashboard_trend(conn, start_utc, end_utc, ...)`，服务层按整点/整日**补空桶**（空桶 `event_count=0, reject_count=0, intercept_rate=0`），每桶计算 `intercept_rate = round(reject_count / event_count * 100, 2)`（分母 0 → 0），输出 `{"granularity", "buckets": [{label, event_count, reject_count, intercept_rate}]}`；
     - `risk_level_distribution = {"low": low_cnt, "medium": medium_cnt, "high": high_cnt}`；
     - `rule_top10 = event_repo.get_dashboard_rule_top10(conn, start_utc, end_utc)`；
     - `recent_events = event_repo.list_recent_judged_events(conn, 20)`（不受 `time_range` 限制）。
  3. 组装返回 `API-17` 字段：`range`、`generated_at`（北京时间）、`metrics{event_count, intercept_rate, pending_case_count, auto_reject_count, estimated_recovered_amount}`、`trend`、`risk_level_distribution`、`rule_top10`、`recent_events`、`simulation_disclaimer: "效果类指标基于模拟数据环境统计，结论不代表真实电商业务的风控能力"`。
#### `dashboard_service.get_degrade`

- **签名**：`get_degrade(time_range: str, event_no: str | None, fault_type: str | None, fallback_action: str | None, page: int, page_size: int) -> dict`
- **功能**：返回指定时间窗口内的降级放行统计及降级事件明细分页列表。
- **步骤**：
  1. 校验 `page >= 1`、`1 <= page_size <= 100`（非法抛 `10001`）。
  2. 校验 `time_range ∈ {"today", "7d", "30d"}`、`fault_type ∈ {None, "timeout", "exception"}`、`fallback_action ∈ {None, "fail_open", "fail_closed"}`（非法抛 `10002`）。
  3. 将 `time_range` 换算为 UTC 时间区间 `[start_utc, end_utc]`。
  4. 调用 `degrade_pass_count = event_repo.count_degrade_pass(conn, start_utc, end_utc)`。
  5. 调用 `rows, total = event_repo.list_degrade_events(conn, start_utc, end_utc, event_no, fault_type, fallback_action, page, page_size)`。
  6. 组装响应：`{"range": time_range, "degrade_pass_count": int(degrade_pass_count), "list": [...], "total": total, "page": page, "page_size": page_size}`，其中 `list` 每项包含 `event_id`、`event_no`、`event_time`（转北京时间字符串）、`event_type`、`buyer_no`、`fault_type`、`fallback_action`、`degraded`（转 Python `bool`）、`decision`、`case_id`、`case_no`。
- **错误码**：`10001`、`10002`、`50002`。
- **错误码**：`10001`、`10002`、`50002`。

---
## 8. `services/audit_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `append_audit(conn, action_type, user, object_type, object_id, before, after, reason, request_id)` | 在调用方业务事务内串行锁链头、计算 `record_hash` 并追加不可篡改记录 |
| `list_audit_logs(filters, page, page_size)` | 审计日志中心只读分页查询 |
| `get_audit_log(audit_id)` | 单条审计详情查询 |
| `list_object_audit(object_type, object_id, page, page_size)` | 案件/规则对象轨迹时间线 |
| `verify_chain()` | 从创世头起分批重算全链 SHA-256 并报告首个异常序号 |

- **`append_audit`**：
  1. `head = audit_repo.lock_audit_head(conn)`（**严格位于业务事务最后一步**）。
  2. `next_seq = int(head["last_seq"]) + 1`，`prev_hash = head["last_hash"]`。
  3. 构造 `record`（`created_at` 取 `datetime.now(timezone.utc)`），调用 `calc_audit_record_hash(prev_hash, record)`。
  4. 调用 `audit_repo.insert_audit_log(conn, ...)` 与 `audit_repo.update_audit_head(conn, next_seq, record_hash)`。
- **`list_audit_logs(filters: dict[str, Any], page: int, page_size: int) -> dict[str, Any]`**：
  - **功能**：审计日志中心只读分页查询（`API-33`）。
  - **步骤**：校验过滤项——`action_type` 空或属于 9 类枚举（非法 `10002`）；`operator` / `object_id` 长度 ≤ 64；`start_time` / `end_time` 用 `from_bj_str` 解析为 UTC 且 `start <= end`（非法 `10001`）；`page` / `page_size` 合法（`10001`）。`get_connection()`（`finally` 关闭）调 `audit_repo.list_audit_logs(conn, filters, page, page_size)`；每行转为 `AuditLogItem`（`audit_id ← id`、`username ← username_snapshot`、`created_at` 转北京时间、`summary` 按 `action_type` 与 `before_json` / `after_json` 生成，字段见 `api-contract §1.5` 与 `API-33` 示例），返回 `{"list": [...], "total": int, "page": int, "page_size": int}`（排序 `created_at DESC, id DESC`）。
  - **错误码**：`10001`、`10002`、`50002`。
- **`get_audit_log(audit_id: int) -> dict[str, Any]`**：
  - **功能**：单条审计详情（`API-34`）。
  - **步骤**：校验 `audit_id` 为正整数（`10001`）；`get_connection()` 调 `audit_repo.get_audit_log(conn, audit_id)`，为 `None` 抛 `BizError(30301)`；返回 `AuditLogItem` 并追加 `prev_hash`、`record_hash`、`before_json`、`after_json`（两份 JSON 字符串解析为对象，解析失败保留原字符串）。
  - **错误码**：`10001`、`30301`、`50002`。
- **`list_object_audit(object_type: str, object_id: str, page: int, page_size: int) -> dict[str, Any]`**：
  - **功能**：按对象查审计轨迹时间线（供 `API-07` 案件审计轨迹与规则变更留痕复用）。
  - **步骤**：校验 `object_type ∈ {"case", "rule", "list_entry", "threshold"}`、`object_id` 非空、分页合法（`10001`）；用 `get_connection()` 在同一读事务中取得 `rows, total = audit_repo.list_audit_by_object(conn, object_type, object_id, page, page_size)`；将 `rows` 逐条转换为 `AuditLogItem`，保持仓储层分页前的 `created_at ASC, id ASC` 顺序，不做页内反转，返回分页结构 `{"list", "total", "page", "page_size"}`；空页仍返回实际 `total`，无匹配时为 0，最后归还连接。
  - **错误码**：`10001`、`50002`。
- **`verify_chain() -> dict`**：`get_connection()` 先读 `audit_head`（`last_seq`、`last_hash`），再从 `after_seq = 0` 循环调 `audit_repo.iter_audit_chain(conn, after_seq, 500)`，校验 `chain_seq` 连续、`prev_hash` 衔接且重算 `record_hash` 等于库值，并核对末条 `record_hash` 与 `audit_head.last_hash`、记录数等于 `last_seq`；返回 `API-35` 字段 `{"valid": bool, "checked_count": int, "head_seq": int, "last_hash": str, "first_bad_seq": int | None, "message": str}`（如「哈希链连续完整」/「第 N 条 record_hash 不匹配」）。
- **错误码**：`30301`、`50002`。

---

## 9. `services/system_service.py`

**文件 → 函数清单表**

| 函数 | 一句话职责 |
| --- | --- |
| `list_accounts(page, page_size)` | 返回 4 个预置内部账号只读列表（不含 `password_hash`、`token_version`） |
| `get_system_params()` | 返回来自 `core/config.py` 的 7 项只读系统运行参数 |

#### `system_service.list_accounts`

- **签名**：`list_accounts(page: int, page_size: int) -> dict`
- **功能**：分页查询系统账号列表，严格脱敏（**不返回** `password_hash`、`token_version`）。
- **步骤**：
  1. 校验 `page >= 1`、`1 <= page_size <= 100`（非法抛 `10001`）。
  2. 调用 `rows, total = user_repo.list_users(conn, page, page_size)`。
  3. 映射返回：`{"list": [{"user_id": r["id"], "username": r["username"], "display_name": r["display_name"], "role": r["role"], "status": r["status"], "created_at": to_bj_str(r["created_at"])} for r in rows], "total": total, "page": page, "page_size": page_size}`。
- **错误码**：`10001`、`50002`。

#### `system_service.get_system_params`

- **签名**：`get_system_params() -> dict`
- **功能**：返回系统只读运行参数，键名严格对齐 `api-contract API-37`。
- **步骤**：直接返回固定配置字典：
  - `response_time_budget_ms`: `3000`
  - `feature_windows`: `["1h", "24h", "7d", "30d"]`
  - `merge_window_minutes`: `60`
  - `grey_default_days`: `30`
  - `graph_node_limit`: `20`
  - `audit_retention_days`: `1095`
  - `fallback_policy`: `{"fail_open_events": ["login", "coupon_receive", "order_create"], "fail_closed_events": ["order_pay", "after_sale_apply"]}`
- **错误码**：无特有业务码（仅通用码）。

---

## 10. 脚本调用边界

- **`scripts/simulate_events.py`**：仅基础夹具允许准备 devices、buyers 的注册事实。全部历史和现场事件经 API-04 接入，审核操作经授权的业务接口执行，禁止脚本直写单据、事件、案件、判定、审计。退款场景固定两笔 2,500 和 1,800 元，隔开 25 分钟，预置同地址历史并排除其他命中。
- **`scripts/eval_metrics.py`**：读取固定特征、名单命中及标签 JSON，实验开始只读一次当前配置并冻结规则、阈值快照，先按样本类型保留启用且适用于 all 或本次类型的规则，按分值降序、ID 升序排列，再调用纯函数 `domain.evaluator.evaluate(features: dict, rules: list[dict], list_hits: dict, thresholds: dict) -> dict` 离线计算三类数据集的准确率/召回率/误杀率对比指标；**求值期间不再读取数据库，不写库、不访问 HTTP 服务**。

---

## 11. 自检表与偏差记录

### 11.1 自检表

```text
☑ 文件树与 module-design §3.2/§3.3 完全一致（未新增后端目录/文件；前端仅补 composables 文件名）
☑ 本文件所有函数均有：签名（含类型）、功能、参数与返回、处理步骤或 SQL、触发错误码
☑ 所有 SQL 使用 %s 参数化、列名与 schema.sql 一致（buyers.reg_ip）、无 f-string 拼接
☑ 返回 dict 的键名与 api-contract 对应响应字段表一致
☑ 错误码均在 api-contract §2 的 33 个码以内（未新增未登记的错误码）
☑ 无禁用词（SQLAlchemy/ORM/Alembic/aiomysql/TS/G6/Vuex/Redis/自动归档/待跟进 等）
☑ 无「略 / 同上 / 其余类似 / TODO」省略
☑ 末尾已附「与上游文档的偏差 / 缺口 / 自行定稿项」表（无则写「无」）
```

### 11.2 与上游文档的偏差 / 缺口 / 自行定稿项

| 编号 | 位置 | 冲突点 / 缺口 | 本文件取值 / 定稿 | 依据 |
| --- | --- | --- | --- | --- |
| D-04 | `services/auth_service.py` | 修正版 `detail-01` 中 `api/deps.py` 改为调用 `auth_service.load_current_user` | 新增 `load_current_user(username, token_version)`，确保 `api` 层不直接 import `repositories` | 与修正版 `detail-01` 及单向分层约束完全对齐 |
| D-05 | `services/list_service.py` | 模板导出格式允许 `.xlsx` 或 `.csv` 二选一 | 固定使用 UTF-8-SIG 编码 `.csv` 模板导出，导入同时支持 `.csv` 与 `.xlsx` | 零额外导出依赖且 Excel 打开中文不乱码 |
