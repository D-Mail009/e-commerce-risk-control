# docs/detail-01-backend-core.md

> 对应上游：PRD V1.6 / UI V1.3 / architecture / module-design V1.2 / api-contract V1.2 / schema.sql

## 目录

- [0. 新增辅助常量/函数汇总与异常抛出约定](#0-新增辅助常量函数汇总与异常抛出约定)
- [1. `main.py` 与 `api/deps.py`](#1-mainpy-与-apidepspy)
- [2. `core/*` 基础层（5 个文件）](#2-core-基础层5-个文件)
- [3. `domain/*` 领域层（4 个文件）](#3-domain-领域层4-个文件)
- [4. `repositories/*` 仓储层（8 个文件）](#4-repositories-仓储层8-个文件)
- [5. 依赖清单、自检表与偏差记录](#5-依赖清单自检表与偏差记录)

---

## 0. 新增辅助常量/函数汇总与异常抛出约定

### 0.1 本文件新增辅助常量/函数汇总表

| 所属文件 | 名称 | 类型 | 一句话职责 |
| --- | --- | --- | --- |
| `core/config.py` | `_get_env_int` / `_get_env_bool` / `validate_startup_config` | 函数 | 读取强类型环境变量并在启动时校验 `JWT_SECRET` 等必配项 |
| `core/database.py` | `init_pool` / `close_pool` / `set_session_max_execution_time` | 函数 | 管理 `PooledDB` 生命周期与会话级只读执行超时设置 |
| `core/response.py` | `generate_request_id` / `parse_expire_at_bj` | 函数 | 生成 `req_YYYYMMDDHHmmss_<6hex>` 请求 ID；解析名单到期日（兼容 `YYYY-MM-DD` 与 `YYYY-MM-DD HH:mm:ss`） |
| `domain/hash_util.py` | `REQUEST_HASH_FIELDS` / `AUDIT_HASH_FIELDS` / `canonical_audit_payload` | 常量/函数 | 固定 `request_hash` 与审计哈希链规范化字段清单及排序规则 |
| `domain/ast_validator.py` | `FEATURE_TYPES` / `FEATURE_DEFAULTS` / `ALLOWED_OPS_BY_TYPE` | 常量 | 14 项特征类型、缺省值及各类型合法操作符白名单 |
| `domain/evaluator.py` | `_match_condition` / `_match_group` / `_score_to_level_decision` | 内部函数 | 拆分单条件求值、条件组 AND 求值与分值映射三档决策 |
| `repositories/subject_repo.py` | `query_one_hop_relations` / `count_buyer_recent_events` | 函数 | 为 `API-06` 组装一跳关联图谱源数据及买家近 1 小时事件/拦截统计 |
| `repositories/event_repo.py` | `get_dashboard_*` / `list_degrade_events` / `count_degrade_*` | 函数 | 承接 `API-17` 与 `API-18` 的态势大盘与降级监控只读聚合 SQL |
| `repositories/case_repo.py` | `has_pending_blacklist_confirm` / `has_unfinished_recovery_batch` | 函数 | 承接 `API-14` 手动归档前置校验与 `API-06` 恢复/待确认批次装配 |

### 0.2 异常抛出与分层转译约定

| 分层 / 模块 | 允许抛出的异常 | 调用方处理方式 |
| --- | --- | --- |
| `main.py` / `api/deps.py` | `BizError(30101 / 30102 / 30103 / 30201)` | 全局异常处理器转为对应 HTTP 401/403 统一信封 |
| `core/config.py` | `RuntimeError`（启动期缺失必填配置） | 阻止进程启动 |
| `core/security.py` | `BizError(30101 / 30102)` | 由全局异常处理器转 HTTP 401 |
| `core/response.py` | `BizError(10001)`（时间/日期/金额格式非法） | 由全局异常处理器转 HTTP 200 + `10001` |
| `domain/*` | **不抛 `BizError`、不依赖数据库**；仅返回错误列表（`ast_validator`）或抛 `ValueError`（非法内部参数） | 由 `services/*` 转译为 `10001` / `10003` |
| `repositories/*` | **不抛 `BizError`、不捕获业务冲突、不 `commit`、不自己开连接**；仅原样抛出 `pymysql.MySQLError`（含 `IntegrityError`、`OperationalError`） | `services/*` 捕获 1062（唯一键冲突）分流幂等/业务码；捕获超时/断连转入 T3 或 `50002` |

---

## 1. `main.py` 与 `api/deps.py`

### 1.1 `main.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `APP_TITLE` | 应用标题常量 `"电商风险控制系统"` |
| `ROUTER_SPECS` | 9 个业务路由模块的注册元信息表（前缀统一 `/api`，附 tags） |
| `request_id_middleware` | 为每个请求读取或生成 `request_id`，写入 `request.state.request_id` 与响应头 `X-Request-Id` |
| `create_app` | 构建 FastAPI 实例、校验配置、注册中间件/异常处理器/9 个路由并绑定连接池生命周期 |
| `app` | 供 `uvicorn main:app` 加载的模块级 FastAPI 实例 |

#### `APP_TITLE` & `ROUTER_SPECS`
- **签名**：`APP_TITLE: str = "电商风险控制系统"`；`ROUTER_SPECS: tuple[tuple[str, str], ...]`
- **功能**：集中声明 9 个路由注册项：`auth`（认证与会话）、`ingest`（事件接入）、`cases`（审核工作台）、`simulate`（事件仿真）、`dashboard`（态势大盘）、`rules`（规则与阈值）、`lists`（黑白灰名单）、`audit`（审计日志中心）、`system`（系统与账号配置），前缀均为 `/api`。
- **参数与返回**：常量，无运行时参数。
- **处理步骤或 SQL**：无数据库操作；与 `module-design §3.2` 和 `api-contract §1.4` 逐项一致。
- **触发的错误码**：无。

#### `request_id_middleware(request: Request, call_next: Callable) -> Response`
- **签名**：`async def request_id_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response`
- **功能**：沿用合法的请求头 `X-Request-Id`，否则调用 `core.response.generate_request_id()` 生成，写入 `request.state.request_id` 并回写响应头 `X-Request-Id`。
- **参数与返回**：入参 FastAPI `Request` 与下游 `call_next`；返回附加了 `X-Request-Id` 响应头的 `Response`。
- **处理步骤或 SQL**：
  1. 读取 `request.headers.get("X-Request-Id")`，校验符合正则 `^[A-Za-z0-9_-]{8,64}$` 则沿用，否则生成 `req_YYYYMMDDHHmmss_<6位小写hex>`。
  2. 写入 `request.state.request_id = request_id`。
  3. 调用 `response = await call_next(request)`。
  4. 写入 `response.headers["X-Request-Id"] = request_id` 后返回。
- **触发的错误码**：无（异常由 `register_exception_handlers` 兜底，但中间件确保发生异常前 `request.state.request_id` 已就绪）。

#### `create_app() -> FastAPI`
- **签名**：`def create_app() -> FastAPI`
- **功能**：创建 FastAPI 应用实例，完成启动校验、连接池生命周期管理、异常处理器与路由注册；**不注册 CORS**，不挂载静态目录。
- **参数与返回**：无入参；返回配置完成的 `FastAPI` 实例。
- **处理步骤或 SQL**：
  1. 绑定 `lifespan` 上下文管理器：启动阶段依次调用 `validate_startup_config()` 与 `init_pool()`；退出阶段调用 `close_pool()`。
  2. 实例化 `FastAPI(title=APP_TITLE, lifespan=lifespan)`。
  3. 注册 `request_id_middleware`（置于全局异常处理注册之前，确保任意路由异常响应均带回 `request_id`）。
  4. 调用 `register_exception_handlers(app)` 注册 `BizError`、`RequestValidationError`、`StarletteHTTPException`（404/405 映射 `30301`）与兜底 `Exception`（`50001`）。
  5. 依次通过 `app.include_router(module.router, prefix="/api", tags=[tag])` 注册全部 9 个路由（数据库读写路由全部为普通 `def`，交 FastAPI 默认线程池执行）。
  6. 明确不调用 `CORSMiddleware`，不挂载 `StaticFiles`。
- **触发的错误码**：启动期 `RuntimeError`（配置缺失）；运行时由各处理器输出对应错误码。

#### `app`
- **签名**：`app: FastAPI = create_app()`
- **功能**：暴露给 `uvicorn main:app --host 127.0.0.1 --port 8000` 的入口对象。
- **参数与返回**：模块级实例。
- **处理步骤或 SQL**：直接调用 `create_app()`；不执行额外建表或迁移脚本。
- **触发的错误码**：无。

---

### 1.2 `api/deps.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `CurrentUser` | 鉴权通过后的不可变当前操作人数据类（`id, username, display_name, role, status`） |
| `get_request_id` | 从 `request.state.request_id` 提取当前请求 ID 并供路由显式透传给 service |
| `get_current_user` | 解析 `Authorization: Bearer` 令牌、点查 `users` 校验启停态与 `token_version` 并返回权威库角色 |
| `require_roles` | 返回 FastAPI 依赖函数，校验 `current_user.role` 是否位于允许集合内 |

#### `CurrentUser`
- **签名**：`@dataclass(frozen=True) class CurrentUser: id: int; username: str; display_name: str; role: str; status: str`
- **功能**：承接内部后台登录用户（对应 `users.id`，严禁与买家 `buyers.id` 混用）。
- **参数与返回**：字段 `id`（`users.id`）、`username`、`display_name`、`role`（`reviewer` / `strategist` / `admin`）、`status`（`active` / `disabled`，取自库中实时值，供 `API-03` 返回）。
- **处理步骤或 SQL**：纯数据结构；不暴露 `password_hash`、`token_version`。
- **触发的错误码**：无。

#### `get_request_id(request: Request) -> str`
- **签名**：`def get_request_id(request: Request) -> str`
- **功能**：在 FastAPI 依赖注入阶段从 `request.state` 读取中间件写入的 `request_id`，供路由显式传入需要写审计的 service。
- **参数与返回**：入参 `Request`；返回 `str`（若缺失则回退调用 `generate_request_id()` 并回填 `request.state.request_id`）。
- **处理步骤或 SQL**：读取 `getattr(request.state, "request_id", None)`；非空直接返回，否则生成并赋值后返回。严禁使用模块级全局变量传递。
- **触发的错误码**：无。

#### `get_current_user(request: Request) -> CurrentUser`
- **签名**：`def get_current_user(request: Request) -> CurrentUser`
- **功能**：执行全站统一令牌鉴权与每次请求的实时账号状态核验（角色一律取库中权威值）。
- **参数与返回**：入参 `Request`；返回 `CurrentUser`。
- **处理步骤或 SQL**：
  1. 读取 `auth_header = request.headers.get("Authorization")`。若缺失、非 `"Bearer "` 开头或去除前缀后为空串，抛 `BizError(30101)`。
  2. 调用 `claims = decode_access_token(token)`（内部校验 HS256 签名、`exp`、`sub`、`tv`，失败抛 `30102`）。
  3. 取 `username = claims["sub"]`、`token_version = claims["tv"]`（非 `str` 或非 `int` 抛 `30102`）。
  4. 调用 `auth_service.load_current_user(username, token_version)`（内部按 username 点查 `users` 并校验 `status`/`token_version`，实现见 `docs/detail-02-backend-services.md`；`api` 不直接 import `repositories`，保持 `api → services → repositories` 单向分层）。
  5. 若查无记录 → 抛 `BizError(30102)`；若 `row["status"] != "active"` → 抛 `BizError(30103)`；若 `row["token_version"] != token_version` → 抛 `BizError(30102)`。
  6. 构造并返回 `CurrentUser(id=row["id"], username=row["username"], display_name=row["display_name"], role=row["role"], status=row["status"])`。
- **触发的错误码**：`30101`（缺头/格式非法）、`30102`（无效/过期/版本不符/账号不存在）、`30103`（账号已停用）、`50002`（DB 异常）。

#### `require_roles(*roles: str) -> Callable`
- **签名**：`def require_roles(*roles: str) -> Callable[[CurrentUser], CurrentUser]`
- **功能**：生成 RBAC 角色校验依赖，供路由函数通过 `Depends(require_roles("reviewer"))` 等方式注入。
- **参数与返回**：入参可变长角色字符串（必须属于 `domain.enums.ROLES`）；返回内层依赖函数 `def _checker(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser`。
- **处理步骤或 SQL**：
  1. 注册期校验 `roles` 非空且均为合法角色枚举，否则 `raise ValueError`。
  2. 运行期判定 `current_user.role in allowed_roles`；不命中则抛 `BizError(30201)`；命中返回 `current_user`。
- **触发的错误码**：继承 `get_current_user` 的 `30101`/`30102`/`30103`/`50002`，以及角色不匹配 `30201`。

---

## 2. `core/*` 基础层（5 个文件）

### 2.1 `core/config.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | MySQL 8.0+ 连接参数常量（来自 `os.environ`） |
| `JWT_SECRET` / `JWT_ALGORITHM` / `JWT_EXPIRE_SECONDS` | JWT HS256 签名密钥、算法与有效期（8 小时 = 28800 秒） |
| `POOL_MAX_CONNECTIONS` / `POOL_MIN_CACHED` / `POOL_RECYCLE_SECONDS` / `POOL_MAX_USAGE` | `DBUtils.PooledDB` 连接池容量、缓存与淘汰参数 |
| `DB_READ_TIMEOUT_SECONDS` / `DECISION_BUDGET_MS` | 读超时（1 秒）与 T2 判定总预算（3000 毫秒） |
| `FAULT_INJECT_ENABLED` | 故障注入总开关（默认 `False`，关闭时忽略 `simulate_fault`） |
| `FEATURE_WINDOWS` / `MERGE_WINDOW_MINUTES` / `GREY_DEFAULT_DAYS` / `GRAPH_MAX_NODES` / `AUDIT_RETENTION_DAYS` | `API-37` 只读系统运行参数常量 |
| `_get_env_int` / `_get_env_bool` / `validate_startup_config` | 环境变量解析与启动期必配项校验 |

#### 常量清单（仅读取 `os.environ`，不读外部配置文件）
- `DB_HOST: str = os.environ.get("DB_HOST", "127.0.0.1")`
- `DB_PORT: int = _get_env_int("DB_PORT", 3306)`
- `DB_NAME: str = os.environ.get("DB_NAME", "risk_control")`
- `DB_USER: str = os.environ.get("DB_USER", "")`
- `DB_PASSWORD: str = os.environ.get("DB_PASSWORD", "")`
- `JWT_SECRET: str = os.environ.get("JWT_SECRET", "")`
- `JWT_ALGORITHM: str = "HS256"`
- `JWT_EXPIRE_SECONDS: int = _get_env_int("JWT_EXPIRE_SECONDS", 28800)`
- `POOL_MAX_CONNECTIONS: int = _get_env_int("POOL_MAX_CONNECTIONS", 10)`
- `POOL_MIN_CACHED: int = _get_env_int("POOL_MIN_CACHED", 2)`
- `POOL_RECYCLE_SECONDS: int = _get_env_int("POOL_RECYCLE_SECONDS", 3600)`
- `POOL_MAX_USAGE: int = _get_env_int("POOL_MAX_USAGE", 1000)`
- `DB_READ_TIMEOUT_SECONDS: int = _get_env_int("DB_READ_TIMEOUT_SECONDS", 1)`
- `DECISION_BUDGET_MS: int = _get_env_int("DECISION_BUDGET_MS", 3000)`
- `FAULT_INJECT_ENABLED: bool = _get_env_bool("FAULT_INJECT_ENABLED", False)`
- `FEATURE_WINDOWS: tuple[str, ...] = ("1h", "24h", "7d", "30d")`
- `MERGE_WINDOW_MINUTES: int = 60`
- `GREY_DEFAULT_DAYS: int = 30`
- `GRAPH_MAX_NODES: int = 20`
- `AUDIT_RETENTION_DAYS: int = 1095`

#### `_get_env_int(key: str, default: int) -> int`
- **签名**：`def _get_env_int(key: str, default: int) -> int`
- **功能**：安全解析整型环境变量。
- **参数与返回**：入参环境变量名与默认值；返回 `int`。
- **处理步骤或 SQL**：读取 `os.environ.get(key)`；空串或 `None` 返回 `default`；否则 `int(val.strip())`，转换失败抛 `RuntimeError`。
- **触发的错误码**：无（启动期抛 `RuntimeError`）。

#### `_get_env_bool(key: str, default: bool) -> bool`
- **签名**：`def _get_env_bool(key: str, default: bool) -> bool`
- **功能**：解析布尔环境变量（识别 `true/1/yes` 与 `false/0/no`，忽略大小写）。
- **参数与返回**：入参键名与默认值；返回 `bool`。
- **处理步骤或 SQL**：空/未设返回 `default`；小写去空白后命中真值集合返 `True`，命中假值集合返 `False`，其余抛 `RuntimeError`。
- **触发的错误码**：无。

#### `validate_startup_config() -> None`
- **签名**：`def validate_startup_config() -> None`
- **功能**：启动期强校验必填环境变量与合理数值区间。
- **参数与返回**：无入参、无返回。
- **处理步骤或 SQL**：
  1. 若 `not JWT_SECRET` 或 `len(JWT_SECRET) < 16`，直接 `raise RuntimeError("环境变量 JWT_SECRET 缺失或长度不足 16 位")`，拒绝启动；若 `not DB_USER`，`raise RuntimeError("环境变量 DB_USER 缺失，请先设置数据库用户名")`（与 `sql/init_db.py` 一致，不设 `root` 默认值）。
  2. 校验 `DB_PORT > 0`、`POOL_MAX_CONNECTIONS >= POOL_MIN_CACHED >= 0`、`DB_READ_TIMEOUT_SECONDS >= 1`、`DECISION_BUDGET_MS >= 500`、`JWT_EXPIRE_SECONDS >= 60`。
- **触发的错误码**：无（阻止进程启动）。

---

### 2.2 `core/database.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `_pool` / `_tx_state` | 全局 `PooledDB` 实例与线程局部事务防嵌套标记 |
| `_create_raw_conn` | 供 `PooledDB` 调用的底层 `pymysql.connect` 工厂，显式注入 `read_timeout` 与 UTC 会话时区 |
| `init_pool` / `close_pool` | 初始化或关闭全局连接池 |
| `get_connection` | 从池中借出连接（`PooledDB(ping=1)` 借出探活、`maxusage` 到次重建，不按连接年龄淘汰），只读场景在 `finally` 中归还 |
| `transaction` | 显式短事务上下文管理器（禁止嵌套，正常 `commit`，异常 `rollback`，退出归还） |
| `query_one` / `query_all` | `DictCursor` 单行/多行参数化查询薄封装 |
| `execute` / `execute_insert` | 参数化 DML 写封装（分别返回 `rowcount` 与 `lastrowid`） |
| `set_session_max_execution_time` | 安全设置或清零当前会话 `max_execution_time`（毫秒） |

#### `_create_raw_conn() -> pymysql.connections.Connection`
- **签名**：`def _create_raw_conn() -> pymysql.connections.Connection`
- **功能**：构造底层 PyMySQL 同步连接，统一字符集、UTC 时区、`DictCursor` 与超时参数。
- **参数与返回**：无入参；返回原始 `pymysql.connections.Connection`。
- **处理步骤或 SQL**：
  1. 调用 `pymysql.connect(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD, database=DB_NAME, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor, autocommit=False, connect_timeout=3, read_timeout=DB_READ_TIMEOUT_SECONDS, write_timeout=3)`。
  2. 执行会话初始化 SQL：`SET time_zone = '+00:00'`。
- **触发的错误码**：原样抛 `pymysql.OperationalError`（由上层转 `50002`）。

#### `init_pool() -> None` & `close_pool() -> None`
- **签名**：`def init_pool() -> None` / `def close_pool() -> None`
- **功能**：初始化或关闭 `DBUtils.PooledDB` 单例。
- **参数与返回**：无入参、无返回。
- **处理步骤或 SQL**：
  - `init_pool()`：`PooledDB(creator=_create_raw_conn, maxconnections=POOL_MAX_CONNECTIONS, mincached=POOL_MIN_CACHED, maxcached=POOL_MAX_CONNECTIONS, maxusage=POOL_MAX_USAGE, blocking=True, ping=1)`；注意因使用自定义 `creator=_create_raw_conn`，`read_timeout` 与 UTC 时区已在底层连接建立时绑定。
  - `close_pool()`：若 `_pool` 非空则调用 `_pool.close()` 并置 `None`。
- **触发的错误码**：无。

#### `get_connection() -> pymysql.connections.Connection`
- **签名**：`def get_connection() -> pymysql.connections.Connection`
- **功能**：从连接池借出一条可用连接；不做自定义连接年龄淘汰，探活与到次重建交给 `PooledDB(ping=1, maxusage=POOL_MAX_USAGE)`。
- **参数与返回**：无入参；返回 `PooledDB` 代理连接对象。
- **处理步骤或 SQL**：
  1. 若 `_pool is None`，调用 `init_pool()` 兜底。
  2. 调用并返回 `conn = _pool.connection()`（`ping=1` 在借出时已探活、无效连接自动重建；`maxusage=POOL_MAX_USAGE` 达到使用次数后归还即重建；`POOL_RECYCLE_SECONDS` 仅保留为配置项对齐总纲 §11，不再按连接年龄主动淘汰）。
- **触发的错误码**：池不可用/连不上时原样抛 `pymysql.OperationalError`（上层转 `50002`）。

#### `transaction() -> Iterator[pymysql.connections.Connection]`
- **签名**：`@contextmanager def transaction() -> Iterator[pymysql.connections.Connection]`
- **功能**：提供显式短事务上下文管理器，严格禁止同线程嵌套事务。
- **参数与返回**：`yield conn`；无返回值。
- **处理步骤或 SQL**：
  1. 检查 `getattr(_tx_state, "in_tx", False)`：若为 `True`，直接 `raise RuntimeError("禁止嵌套事务")`（避免隐式提交/连接耗尽）。
  2. 获取 `conn = get_connection()`，置 `_tx_state.in_tx = True`。
  3. 执行 `conn.begin()`。
  4. `try: yield conn` → 正常退出调用 `conn.commit()`。
  5. `except: conn.rollback(); raise`。
  6. `finally: _tx_state.in_tx = False; conn.close()`（归还连接池）。
- **触发的错误码**：不吞异常，原样向上抛出 `BizError` 或 `pymysql.MySQLError`。

#### `query_one` / `query_all` / `execute` / `execute_insert`
- **签名**：
  - `def query_one(conn: Any, sql: str, params: tuple | list = ()) -> dict[str, Any] | None`
  - `def query_all(conn: Any, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]`
  - `def execute(conn: Any, sql: str, params: tuple | list = ()) -> int`
  - `def execute_insert(conn: Any, sql: str, params: tuple | list = ()) -> int`
- **功能**：统一以 `DictCursor` 与 `%s` 参数化执行 SQL，严禁在内部 `commit`。
- **参数与返回**：入参均为 `(conn, sql, params)`；`query_one` 返回单行 `dict | None`，`query_all` 返回 `list[dict]`，`execute` 返回 `cursor.rowcount`，`execute_insert` 返回 `int(cursor.lastrowid)`。
- **处理步骤或 SQL**：统一 `with conn.cursor() as cur: cur.execute(sql, params)`，分别调用 `fetchone()`、`fetchall()`、读 `cur.rowcount`、读 `cur.lastrowid`。
- **触发的错误码**：原样抛出 `pymysql.MySQLError`。

#### `set_session_max_execution_time(conn: Any, timeout_ms: int) -> None`
- **签名**：`def set_session_max_execution_time(conn: Any, timeout_ms: int) -> None`
- **功能**：为 T2 特征聚合等只读查询设置会话级 `max_execution_time`（毫秒）；`0` 表示恢复默认不限制。
- **参数与返回**：入参 `conn` 与非负整数 `timeout_ms`；无返回。
- **处理步骤或 SQL**：`SET SESSION max_execution_time = %s`（参数 `(max(0, int(timeout_ms)),)`）；调用方在 `finally` 中必须重置为 `0`。
- **触发的错误码**：原样抛出 `pymysql.MySQLError`。

---

### 2.3 `core/security.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `hash_password` | 使用 `bcrypt` 对明文密码加盐哈希，返回 UTF-8 字符串 |
| `verify_password` | 使用 `bcrypt.checkpw` 校验明文密码与库内哈希 |
| `create_access_token` | 签发 HS256 JWT（载荷仅 `{sub, tv, iat, exp}`，有效期 8 小时） |
| `decode_access_token` | 解析并校验 HS256 JWT，异常统一转为 `BizError(30102)` |

#### `hash_password(plain: str) -> str`
- **签名**：`def hash_password(plain: str) -> str`
- **功能**：生成用于 `users.password_hash` 的 bcrypt 哈希字符串。
- **参数与返回**：入参明文密码 `str`；返回 60 位 bcrypt 哈希 `str`。
- **处理步骤或 SQL**：`bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")`。
- **触发的错误码**：无。

#### `verify_password(plain: str, hashed: str) -> bool`
- **签名**：`def verify_password(plain: str, hashed: str) -> bool`
- **功能**：校验登录明文密码是否匹配库内哈希。
- **参数与返回**：入参 `plain`、`hashed`；返回 `bool`。
- **处理步骤或 SQL**：`try: return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8")) except ValueError: return False`。
- **触发的错误码**：无（密码错由 `auth_service.login` 抛 `30104`）。

#### `create_access_token(username: str, token_version: int) -> tuple[str, int]`
- **签名**：`def create_access_token(username: str, token_version: int) -> tuple[str, int]`
- **功能**：签发单 Access Token（HS256），载荷仅含 `{sub, tv, iat, exp}`。
- **参数与返回**：入参 `username` 与当前 `users.token_version`；返回 `(token_str, JWT_EXPIRE_SECONDS)`。
- **处理步骤或 SQL**：
  1. `now_ts = int(time.time())`。
  2. `payload = {"sub": username, "tv": int(token_version), "iat": now_ts, "exp": now_ts + JWT_EXPIRE_SECONDS}`。
  3. `token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)`。
  4. 返回 `(token, JWT_EXPIRE_SECONDS)`。
- **触发的错误码**：无。

#### `decode_access_token(token: str) -> dict[str, Any]`
- **签名**：`def decode_access_token(token: str) -> dict[str, Any]`
- **功能**：解析并验证 Bearer JWT 签名、有效期与必需声明。
- **参数与返回**：入参 JWT 字符串；返回载荷 `dict`（含 `sub`, `tv`, `iat`, `exp`）。
- **处理步骤或 SQL**：
  1. 若 `not token` 或空白，抛 `BizError(30101)`。
  2. 调用 `jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM], options={"require": ["sub", "tv", "iat", "exp"]})`。
  3. 捕获 `jwt.ExpiredSignatureError`、`jwt.InvalidTokenError` 一律抛 `BizError(30102)`。
- **触发的错误码**：`30101`、`30102`。

---

### 2.4 `core/exceptions.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `ErrorCode` | 全局 33 个业务/鉴权/系统错误码常量类（与 `api-contract §2` 逐码一致） |
| `ERROR_MESSAGES` | 错误码 → 默认中文提示文案映射字典 |
| `HTTP_STATUS_BY_CODE` | 错误码 → HTTP 状态码映射规则函数 `http_status_for_code(code)` |
| `BizError` | 统一业务异常类（`code, message, data`） |
| `register_exception_handlers` | 向 FastAPI 注册全部全局异常处理器 |

#### `ErrorCode` & `ERROR_MESSAGES`（33 个错误码，6 段完整列出）

| 段 | 常量名 | 码值 | 默认文案 | HTTP |
| --- | --- | --- | --- | --- |
| 1xxxx | `INVALID_PARAM` | `10001` | 参数缺失或格式非法 | 200 |
| 1xxxx | `INVALID_ENUM` | `10002` | 枚举值非法 | 200 |
| 1xxxx | `INVALID_RULE_OR_THRESHOLD` | `10003` | 规则 AST 或阈值不合法 | 200 |
| 2xxxx | `EVENT_HASH_MISMATCH` | `20001` | 同事件号请求内容不一致 | 200 |
| 2xxxx | `BUYER_NOT_FOUND` | `20002` | 涉事买家未注册 | 200 |
| 2xxxx | `ORDER_NOT_FOUND` | `20003` | 关联订单不存在 | 200 |
| 2xxxx | `LIST_ENTRY_EXISTS` | `20004` | 名单已存在 | 200 |
| 2xxxx | `LIST_IMPORT_INVALID` | `20005` | 批量导入校验失败 | 200 |
| 2xxxx | `RULE_CODE_EXISTS` | `20006` | 规则编码已存在 | 200 |
| 3xxxx（业务） | `CASE_NOT_FOUND` | `30001` | 案件不存在 | 200 |
| 3xxxx（业务） | `CASE_STATUS_INVALID` | `30002` | 案件当前状态不允许该操作 | 200 |
| 3xxxx（业务） | `CASE_ACTION_MISMATCH` | `30003` | 动作与案件来源 / 轮次不匹配 | 200 |
| 3xxxx（业务） | `BLACKLIST_BATCH_INVALID` | `30004` | 黑名单确认批次不存在或已处理 | 200 |
| 3xxxx（业务） | `PENDING_BLACKLIST_CONFIRM` | `30005` | 存在待处理的黑名单确认 | 200 |
| 3xxxx（业务） | `UNFINISHED_RECOVERY` | `30006` | 存在未完成的业务恢复 | 200 |
| 3xxxx（业务） | `CASE_ARCHIVED` | `30007` | 已归档案件不可操作 | 200 |
| 3xxxx（业务） | `REOPEN_OPERATOR_CONFLICT` | `30008` | 重开与认领 / 改判人不得相同 | 200 |
| 3xxxx（业务） | `LIST_ENTRY_IMMUTABLE` | `30009` | 名单当前状态不可编辑 | 200 |
| 3xxxx（鉴权） | `UNAUTHORIZED` | `30101` | 未登录或缺少令牌 | 401 |
| 3xxxx（鉴权） | `TOKEN_INVALID` | `30102` | 令牌失效或已过期 | 401 |
| 3xxxx（鉴权） | `ACCOUNT_DISABLED` | `30103` | 账号已停用 | 401 |
| 3xxxx（鉴权） | `INVALID_CREDENTIALS` | `30104` | 用户名或密码错误 | 401 |
| 3xxxx（鉴权） | `FORBIDDEN` | `30201` | 无权限访问该资源 | 403 |
| 3xxxx（鉴权） | `NOT_FOUND` | `30301` | 请求资源不存在 | 404 |
| 4xxxx | `ROUND_CONFLICT` | `40001` | 案件轮次已变化，请刷新后重试 | 200 |
| 4xxxx | `CASE_CLAIMED_BY_OTHER` | `40002` | 案件已被其他审核员认领 | 200 |
| 4xxxx | `EVENT_IN_PROGRESS` | `40003` | 事件正在判定中，请稍后重试 | 200 |
| 4xxxx | `DUPLICATE_ACTION_DIFF_BODY` | `40004` | 同轮次已提交不同处置内容 | 200 |
| 4xxxx | `BLACKLIST_ENTRY_CHANGED` | `40005` | 黑名单条目状态已变化，请刷新后重新确认 | 200 |
| 4xxxx | `VERSION_CONFLICT` | `40006` | 规则或阈值版本冲突 | 200 |
| 5xxxx | `INTERNAL_ERROR` | `50001` | 系统未捕获异常 | 500 |
| 5xxxx | `DB_UNAVAILABLE` | `50002` | 数据库不可用 | 500 |
| 5xxxx | `FALLBACK_WRITE_FAILED` | `50003` | 兜底事务写入失败 | 500 |

#### `BizError`
- **签名**：`class BizError(Exception): def __init__(self, code: int, message: str | None = None, data: Any = None)`
- **功能**：承载业务错误码、可读消息与可选明细对象（如 `20005` 的 `errors`、`40006` 的 `latest_version`/`your_version`）。
- **参数与返回**：未传 `message` 时自动从 `ERROR_MESSAGES.get(code, "系统未捕获异常")` 填充。
- **处理步骤或 SQL**：无。
- **触发的错误码**：无。

#### `register_exception_handlers(app: FastAPI) -> None`
- **签名**：`def register_exception_handlers(app: FastAPI) -> None`
- **功能**：注册 4 个全局异常处理器，确保所有异常响应均符合统一信封并带回 `request_id` 与响应头 `X-Request-Id`。
- **参数与返回**：入参 `FastAPI` 实例；无返回。
- **处理步骤或 SQL**：
  1. `BizError` → 用 `http_status_for_code(exc.code)`（`30101`~`30104`→401、`30201`→403、`30301`→404、`5xxxx`→500、其余→200）返回 `JSONResponse(status_code=..., content=fail(exc.code, exc.message, request_id, exc.data))`。
  2. `RequestValidationError` → 忽略 Pydantic 内部堆栈，提取首个错误字段路径与简短消息，返回 HTTP 200 + `fail(10001, msg, request_id)`。
  3. `StarletteHTTPException` → 若状态码 404/405，返回 HTTP 404 + `fail(30301, "请求资源不存在", request_id)`；否则按 500 + `50001` 处理。
  4. `Exception` → 记录仅含 `request_id`、异常类名与脱敏摘要的服务端日志（禁止打印密码/令牌），返回 HTTP 500 + `fail(50001, ERROR_MESSAGES[50001], request_id)`。
- **触发的错误码**：`10001`、`30301`、`50001` 及全部 `BizError` 码。

---

### 2.5 `core/response.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `BJ_TZ` / `UTC_TZ` / `DATETIME_FMT` / `DATE_FMT` | 时区常量（`timezone(timedelta(hours=8))`、`timezone.utc`）与格式常量 |
| `generate_request_id` | 生成 `req_YYYYMMDDHHmmss_<6位小写hex>` 请求标识 |
| `ok` / `fail` / `page_result` | 统一响应信封与分页 `data` 构造器 |
| `to_bj_str` / `from_bj_str` / `parse_expire_at_bj` | UTC `datetime` 与北京时间字符串互转及格式校验 |
| `fmt_money` / `mask_phone` | 金额两位小数字符串化与手机号中间四位脱敏 |

#### `generate_request_id() -> str`
- **签名**：`def generate_request_id() -> str`
- **功能**：按 `req_YYYYMMDDHHmmss_<6位hex>` 生成请求追踪 ID。
- **参数与返回**：无入参；返回 `str`。
- **处理步骤或 SQL**：取 `datetime.now(BJ_TZ).strftime("%Y%m%d%H%M%S")` 拼 `secrets.token_hex(3)`。
- **触发的错误码**：无。

#### `ok` / `fail` / `page_result`
- **签名**：
  - `def ok(data: Any = None, request_id: str = "") -> dict[str, Any]`
  - `def fail(code: int, message: str, request_id: str = "", data: Any = None) -> dict[str, Any]`
  - `def page_result(items: list[dict[str, Any]], total: int, page: int, page_size: int) -> dict[str, Any]`
- **功能**：生成与 `api-contract §1.1` / `§1.5` 完全一致的信封和分页字典。
- **参数与返回**：
  - `ok` 返回 `{"code": 0, "message": "ok", "data": data, "request_id": request_id}`。
  - `fail` 返回 `{"code": code, "message": message, "data": data, "request_id": request_id}`。
  - `page_result` 返回 `{"list": items, "total": int(total), "page": int(page), "page_size": int(page_size)}`。
- **处理步骤或 SQL**：纯构造字典，无副作用。
- **触发的错误码**：无。

#### `to_bj_str(dt_utc: datetime | None) -> str | None`
- **签名**：`def to_bj_str(dt_utc: datetime | None) -> str | None`
- **功能**：将库内 UTC `datetime`（naive 或 aware）转为北京时间 `YYYY-MM-DD HH:mm:ss` 字符串。
- **参数与返回**：入参 `None` 返回 `None`；否则返回 19 位格式字符串。
- **处理步骤或 SQL**：若 `dt_utc.tzinfo is None` 视作 UTC（`replace(tzinfo=UTC_TZ)`），再 `astimezone(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")`。
- **触发的错误码**：无。

#### `from_bj_str(s: str) -> datetime`
- **签名**：`def from_bj_str(s: str) -> datetime`
- **功能**：严格校验北京时间 `YYYY-MM-DD HH:mm:ss` 字符串并转为 **naive UTC `datetime`**（用于 PyMySQL `DATETIME(3)` 参数）。
- **参数与返回**：入参 `str`；返回 naive UTC `datetime`。
- **处理步骤或 SQL**：`datetime.strptime(s.strip(), "%Y-%m-%d %H:%M:%S")`，附加 `BJ_TZ` 后转 `UTC_TZ` 并去 `tzinfo`；格式不符抛 `BizError(10001, "时间格式必须为 YYYY-MM-DD HH:mm:ss")`。
- **触发的错误码**：`10001`。

#### `parse_expire_at_bj(s: str | None) -> datetime | None`
- **签名**：`def parse_expire_at_bj(s: str | None) -> datetime | None`
- **功能**：解析名单到期日：兼容 `YYYY-MM-DD`（按当日北京时间 `23:59:59.999`）或 `YYYY-MM-DD HH:mm:ss`。
- **参数与返回**：入参 `None` 或空串返回 `None`；否则返回 naive UTC `datetime`。
- **处理步骤**：到期日按北京时间当日最后 1 毫秒存 UTC。精确到秒的输入也包含该秒最后 1 毫秒，展示不带毫秒。新增或导入灰名单留空时取北京时间今天 + 30 个日历日的日末，黑白留空为永久。到达下一秒即过期，统一按 `expire_at IS NULL OR expire_at > now_utc` 过滤。非法格式抛 `BizError(10001)`。
- **触发的错误码**：`10001`。

#### `fmt_money(v: Decimal | int | float | str | None) -> str`
- **签名**：`def fmt_money(v: Decimal | int | float | str | None) -> str`
- **功能**：金额统一量化为保留两位小数的字符串（如 `"199.00"`）。
- **参数与返回**：`None` 返回 `"0.00"`；否则返回 `f"{Decimal(str(v)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"`。
- **处理步骤或 SQL**：捕获 `InvalidOperation` 抛 `BizError(10001, "金额格式非法")`。
- **触发的错误码**：`10001`。

#### `mask_phone(p: str | None) -> str`
- **签名**：`def mask_phone(p: str | None) -> str`
- **功能**：手机号脱敏中间四位（如 `138****1111`）。
- **参数与返回**：`None` 或空串返回 `""`；长度 `>= 7` 返回 `p[:3] + "****" + p[-4:]`；短号保留首尾脱敏。
- **处理步骤或 SQL**：纯字符串切片。
- **触发的错误码**：无。

---

## 3. `domain/*` 领域层（4 个文件）

### 3.1 `domain/enums.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `ROLES` | 内部角色：`("reviewer", "strategist", "admin")` |
| `EVENT_TYPES` / `FAIL_OPEN_EVENTS` / `FAIL_CLOSED_EVENTS` | 5 类事件及降级放行/兜底转人审分类 |
| `DECISIONS` / `BIZ_STATUSES` / `RISK_LEVELS` / `FAULT_TYPES` | 判定结论、事件业务态、风险等级、故障类型 |
| `CASE_SOURCES` / `CASE_STATUSES` / `CASE_CONCLUSIONS` / `CASE_ACTION_TYPES` | 案件来源、四态、结论与 4 类动作 |
| `AUDIT_ACTION_TYPES` / `AUDIT_OBJECT_TYPES` | 9 类审计动作与 5 类审计对象 |
| `LIST_TYPES` / `LIST_DIMENSIONS` / `LIST_PHYSICAL_STATUSES` / `LIST_EFFECTIVE_STATUSES` | 名单类型、五维主体、物理两态与派生三态 |
| `RULE_CHANGE_TYPES` / `VERIFY_METHODS` / `BLACKLIST_CONFIRM_STATUSES` | 规则变更 3 类、验证方式 3 类、确认态 3 类 |
| `RECOVERY_OBJECT_TYPES` / `RECOVERY_ITEM_RESULTS` / `RECOVERY_OVERALL_RESULTS` | 恢复对象 4 类、单项三分类、整体两态 |

#### 枚举常量值表（与 `module-design §6` 逐字一致）
- `ROLES = ("reviewer", "strategist", "admin")`
- `EVENT_TYPES = ("login", "coupon_receive", "order_create", "order_pay", "after_sale_apply")`
- `FAIL_OPEN_EVENTS = ("login", "coupon_receive", "order_create")`
- `FAIL_CLOSED_EVENTS = ("order_pay", "after_sale_apply")`
- `DECISIONS = ("pass", "review", "reject")`
- `BIZ_STATUSES = ("normal", "suspended", "blocked", "released")`
- `RISK_LEVELS = ("low", "medium", "high")`
- `RISK_LEVEL_RANK = {"low": 1, "medium": 2, "high": 3}`（合并建案等级取最高）
- `FAULT_TYPES = ("timeout", "exception")`
- `CASE_SOURCES = ("system_auto_reject", "system_review")`
- `CASE_STATUSES = ("pending_review", "reviewing", "resolved", "archived")`
- `CASE_CONCLUSIONS = ("auto_reject", "manual_pass", "manual_reject", "manual_reject_blacklist")`
- `CASE_ACTION_TYPES = ("reopen", "manual_dispose", "reverse", "archive")`
- `AUDIT_ACTION_TYPES = ("reopen", "reverse", "biz_recover", "blacklist_remove", "archive", "rule_change", "threshold_change", "manual_dispose", "list_import")`
- `AUDIT_OBJECT_TYPES = ("case", "rule", "threshold", "list_entry", "list_import_batch")`
- `LIST_TYPES = ("black", "white", "grey")`
- `LIST_DIMENSIONS = ("user", "phone", "ip", "device", "address")`
- `LIST_PHYSICAL_STATUSES = ("active", "removed")`
- `LIST_EFFECTIVE_STATUSES = ("active", "expired", "removed")`
- `RULE_CHANGE_TYPES = ("create", "edit", "toggle")`
- `VERIFY_METHODS = ("simulation", "replay", "experience")`
- `BLACKLIST_CONFIRM_STATUSES = ("not_required", "pending", "confirmed")`
- `RECOVERY_OBJECT_TYPES = ("order", "coupon", "after_sale", "login")`
- `RECOVERY_ITEM_RESULTS = ("recovered", "not_required", "failed")`
- `RECOVERY_OVERALL_RESULTS = ("success", "failed")`

---

### 3.2 `domain/hash_util.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `GENESIS_HASH` | 审计哈希链创世前序摘要（64 个 `'0'`） |
| `REQUEST_HASH_FIELDS` | `request_hash` 参与规范化摘要的完整字段升序元组（排除 `simulate_fault`） |
| `AUDIT_HASH_FIELDS` | 审计记录参与 `record_hash` 的完整字段升序元组 |
| `canonical_request_payload` | 提取并归一化 `API-04` 事件请求摘要字段 |
| `calc_request_hash` | 计算规范化事件请求的 SHA-256 小写 hex（64 位） |
| `canonical_audit_payload` | 规范化单条审计记录内容 |
| `calc_audit_record_hash` | 计算 `SHA-256(prev_hash + canonical_json_utf8)` 链式摘要 |

#### 常量
- `GENESIS_HASH: str = "0" * 64`
- `REQUEST_HASH_FIELDS: tuple[str, ...]`（严格 ASCII 升序，**排除 `simulate_fault`**）：
  `("address", "after_sale_no", "amount", "category", "coupon_code", "coupon_name", "coupon_record_no", "device_id", "event_time", "event_type", "expire_at", "face_value", "ip", "login_channel", "order_no", "pay_method", "phone", "product_name", "refund_amount", "refund_reason", "user_id")`
- `AUDIT_HASH_FIELDS: tuple[str, ...]`（严格 ASCII 升序）：
  `("action_type", "after_json", "before_json", "chain_seq", "created_at", "object_id", "object_type", "prev_hash", "reason", "request_id", "user_id", "username_snapshot")`

#### `canonical_request_payload(event: dict[str, Any]) -> dict[str, Any]`
- **签名**：`def canonical_request_payload(event: dict[str, Any]) -> dict[str, Any]`
- **功能**：将 `API-04` 入参字典映射并归一化为固定键序的摘要载体（纯函数，无 DB/时钟/环境依赖）。
- **参数与返回**：入参事件字典（键可含 `shipping_phone`/`shipping_address`/`pay_amount`）；返回固定包含 `REQUEST_HASH_FIELDS` 全部键的 `dict`。
- **处理步骤或 SQL**：
  1. 字段映射：`phone = event.get("phone") or event.get("shipping_phone")`；`address = event.get("address") or event.get("shipping_address")`；`amount = event.get("amount") if event.get("amount") is not None else event.get("pay_amount")`。
  2. 归一化：`amount`/`face_value`/`refund_amount` 非空时统一转为两位小数字符串（如 `"2500.00"`）；`event_time`/`expire_at` 统一为北京时间 `YYYY-MM-DD HH:mm:ss`；空串视作 `None`。
  3. 仅提取 `REQUEST_HASH_FIELDS` 中的键（**显式丢弃 `simulate_fault`**），按元组升序构造 `dict`。
- **触发的错误码**：无（非法金额/时间在 `ingest_service._validate_event` 拦截）。

#### `calc_request_hash(event: dict[str, Any]) -> str`
- **签名**：`def calc_request_hash(event: dict[str, Any]) -> str`
- **功能**：计算 `risk_event.request_hash`（64 位小写 hex）。
- **参数与返回**：入参事件字典；返回 64 位小写十六进制 SHA-256 字符串。
- **处理步骤或 SQL**：
  1. `payload = canonical_request_payload(event)`。
  2. `raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")`。
  3. 返回 `hashlib.sha256(raw).hexdigest()`。
- **触发的错误码**：无。

#### `canonical_audit_payload(record: dict[str, Any]) -> dict[str, Any]`
- **签名**：`def canonical_audit_payload(record: dict[str, Any]) -> dict[str, Any]`
- **功能**：将审计记录归一化为固定键序的哈希输入字典。
- **参数与返回**：入参含 `chain_seq, prev_hash, action_type, user_id, username_snapshot, object_type, object_id, before_json, after_json, reason, request_id, created_at`；返回只含 `AUDIT_HASH_FIELDS` 的 `dict`。
- **处理步骤或 SQL**：`created_at` 统一为 UTC 字符串 `YYYY-MM-DD HH:mm:ss.fff`（精确到毫秒）；`before_json`/`after_json` 为 `dict | list | None`；缺失键填 `None`。
- **触发的错误码**：无。

#### `calc_audit_record_hash(prev_hash: str, record: dict[str, Any]) -> str`
- **签名**：`def calc_audit_record_hash(prev_hash: str, record: dict[str, Any]) -> str`
- **功能**：按 `SHA-256(prev_hash + canonical_json_utf8)` 计算不可篡改链式摘要。
- **参数与返回**：入参 64 位 `prev_hash` 与记录字典；返回 64 位小写 hex。
- **处理步骤或 SQL**：
  1. `payload = canonical_audit_payload({**record, "prev_hash": prev_hash})`。
  2. `body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`。
  3. 返回 `hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()`。
  - **示例输入 → 输出格式**：`prev_hash = "0"*64`，`record = {"chain_seq": 1, "action_type": "reopen", "user_id": 2, "username_snapshot": "reviewer_b", "object_type": "case", "object_id": "CASE202612210001", "before_json": {"status": "resolved"}, "after_json": {"status": "pending_review"}, "reason": "买家申诉", "request_id": "req_20261221140000_a1b2c3", "created_at": "2026-12-21 06:00:00.000"}` → 返回确定性 64 位小写 hex 字符串。
- **触发的错误码**：无。

---

### 3.3 `domain/ast_validator.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `FEATURE_TYPES` | 14 个合法特征名 → 类型（`"number"` / `"bool"`）唯一权威表 |
| `FEATURE_DEFAULTS` | 14 个特征的缺省取值表（与 `architecture §8.1` 一致） |
| `ALLOWED_OPS_BY_TYPE` | 数值/布尔/字符串枚举三类合法操作符白名单 |
| `validate_conditions` | 校验两层受限条件 AST，返回人类可读错误清单（空列表 = 合法） |
| `validate_rule_payload` | 联合校验规则编码、名称、适用事件、`score`、`conditions`、`change_reason`、`verify_method` |

#### `FEATURE_TYPES` 与 `FEATURE_DEFAULTS`（14 项全量表）

| 特征 key | 类型 | 缺省值 |
| --- | --- | --- |
| `user_reg_age_hours` | `number` | `0` |
| `same_device_reg_users_24h` | `number` | `1` |
| `same_ip_reg_users_24h` | `number` | `1` |
| `same_device_coupon_cnt_1h` | `number` | `0` |
| `same_ip_coupon_cnt_1h` | `number` | `0` |
| `same_user_coupon_cnt_1h` | `number` | `0` |
| `same_device_order_cnt_1h` | `number` | `0` |
| `same_user_unpaid_order_cnt_24h` | `number` | `0` |
| `same_user_login_ip_city_diff` | `bool` | `False` |
| `same_user_order_pay_cnt_1h` | `number` | `0` |
| `same_address_refund_users_30d` | `number` | `0` |
| `same_phone_refund_rate_24h` | `number` | `0.0` |
| `same_user_high_value_refund_cnt_7d` | `number` | `0` |
| `is_proxy_or_idc_ip` | `bool` | `False` |

#### `ALLOWED_OPS_BY_TYPE`
- `"number"`: `(">", ">=", "<", "<=", "==")`
- `"bool"`: `("==",)`
- `"string"`: `("==", "in")`（预留给枚举型条件校验）

#### `validate_conditions(conditions_json: Any) -> list[str]`
- **签名**：`def validate_conditions(conditions_json: Any) -> list[str]`
- **功能**：纯函数校验规则两层 JSON AST 合法性，返回所有错误描述（不含异常抛出）。
- **参数与返回**：入参 `conditions_json`；返回 `list[str]`（空表示通过）。
- **处理步骤或 SQL**（逐条按序检查）：
  1. 顶层必须是 `dict` 且仅允许键 `groups`；否则报「条件根对象必须是仅包含 groups 的 JSON 对象」。
  2. `groups` 必须是 `list`，长度 `1 <= len(groups) <= 2`；否则报「条件组数量必须为 1~2 组」。
  3. 逐组（序号 `g_idx` 从 1 起）：
     - 必须是 `dict`，禁止嵌套 `groups` 字段；键仅允许 `logic` 与 `conditions`。
     - `logic` 必须为 `"AND"`（组间 OR、组内 AND）；否则报「第 {g_idx} 组 logic 必须为 AND」。
     - `conditions` 必须为 `list` 且 `1 <= len <= 5`；空组报「第 {g_idx} 组不能为空」，超 5 条报「第 {g_idx} 组条件数不能超过 5 条」。
     - 累加总条数 `total`，若 `total > 10` 报「整条规则条件总数不能超过 10 条」。
  4. 逐条件（`c_idx` 从 1 起）：
     - 必须是 `dict`，键仅允许 `feature`、`op`、`value`（未知字段报「第 {g_idx} 组第 {c_idx} 条含未知字段」）。
     - `feature` 必须在 `FEATURE_TYPES` 中，否则报「第 {g_idx} 组第 {c_idx} 条特征名非法」。
     - `op` 必须在 `ALLOWED_OPS_BY_TYPE[f_type]` 中，否则报「第 {g_idx} 组第 {c_idx} 条操作符不适用于该特征类型」。
     - 值类型强校验（**布尔不接受数字 `0/1`，数值不接受布尔 `True/False`**）：
       - `f_type == "bool"`：`isinstance(value, bool)`，否则报「布尔特征仅接受 true/false」。
       - `f_type == "number"`：`isinstance(value, (int, float)) and not isinstance(value, bool)`。
  5. 返回错误列表。
- **触发的错误码**：不直接抛错；由 `rule_service` 将非空列表转译为 `BizError(10003, errors[0])`。

#### `validate_rule_payload(...) -> list[str]`
- **签名**：`def validate_rule_payload(rule_code: str | None, rule_name: str, event_type: str, score: int, conditions: Any, change_reason: str, verify_method: str, is_create: bool) -> list[str]`
- **功能**：汇总校验规则新增/编辑全部业务字段。
- **参数与返回**：返回错误字符串列表。
- **处理步骤或 SQL**：`is_create=True` 时校验 `rule_code` 符合 `^[A-Z0-9-]{2,32}$`；校验 `2 <= len(rule_name.strip()) <= 40`；`event_type in ("all", *EVENT_TYPES)`；`isinstance(score, int) and not isinstance(score, bool) and 1 <= score <= 100`；`5 <= len(change_reason.strip()) <= 200`；`verify_method in VERIFY_METHODS`；合并 `validate_conditions(conditions)`。
- **触发的错误码**：不直接抛错（由 `rule_service` 映射为 `10001`/`10002`/`10003`）。

---

### 3.4 `domain/evaluator.py`

**文件 → 函数/常量清单表**

| 名称 | 一句话职责 |
| --- | --- |
| `_match_condition` | 执行单条条件比较（按白名单分支，禁止动态执行表达式） |
| `_short_circuit` | 构造黑/白名单短路时的统一返回结构（`hit_rules=[]`、`short_circuit` 标记） |
| `_match_group` | 执行单条件组内全部条件的 AND 求值并收集证据明细 |
| `_score_to_level_decision` | 按 `thresholds` 映射 `(risk_score) -> (decision, risk_level)` |
| `evaluate` | 唯一纯求值核心函数（T2、仿真 `API-15`、`eval_metrics.py` 三端一致复用） |

#### `evaluate(features, rules, list_hits, thresholds) -> dict`
- **签名**：`def evaluate(features: dict[str, Any], rules: list[dict[str, Any]], list_hits: dict[str, Any], thresholds: dict[str, int]) -> dict[str, Any]`
- **功能**：零外部依赖（不访问 DB、HTTP、时钟、环境变量、全局可变状态），执行「黑 > 白 > 灰 +30 → 启用规则累加 → 封顶 100 → 阈值三档映射」完整判定。
- **参数与返回**：
  - 入参：
    - `features`：14 项特征 dict（缺失 key 时按 `FEATURE_DEFAULTS` 兜底，布尔特征显式按 `bool` 校验）。
    - `rules`：规则 list，每项含 `id, rule_code, rule_name, version, rule_version_id, score, enabled, conditions`；其中 `conditions` 必须是**已解析的 dict**（`{"groups": [...]}`）。`evaluate` 不解析 `conditions_json` 字符串，调用方（`ingest_service` / `simulate_service` / 效果验证脚本）须先 `json.loads(row["conditions_json"])` 并挂到 `conditions` 键再传入。
    - 只加载 `enabled=1 AND event_type IN ('all', %s)` 的当前版本，参数为本笔事件类型。过滤后再按 `score DESC, id ASC` 取版本、计数与求值，名单短路也仅记录适用版本。求值器只接收已筛选的列表。
    - `list_hits`：`{"black": list[dict], "white": list[dict], "grey": list[dict]}`，条目含 `list_entry_id, dimension, value`。
    - `thresholds`：`{"review": int, "reject": int}`。
  - 返回 `dict`（键名严格对齐 `api-contract §1.5` 与 `API-06`/`API-15`；`degraded` 由调用方补充）：
    - `decision`: `"pass" | "review" | "reject"`
    - `risk_level`: `"low" | "medium" | "high"`
    - `risk_score`: `int`（`0..100`）
    - `rule_score_raw`: `int`（未封顶原始总分）
    - `list_basis`: `{"black": [...], "white": [...], "grey": [...], "grey_score": 0|30, "short_circuit": None|"black"|"white"}`
    - `hit_rules`: `[{"rule_id", "rule_code", "rule_name", "rule_version_id", "version", "score", "matched_groups": [{"group_no", "conditions": [{"feature", "actual_value", "op", "compare_value"}]}]}]`
    - `rule_version_ids`: `list[int]`（所有参与本次求值的启用规则 `rule_version_id`）
    - `thresholds`: `{"review": int, "reject": int}`
- **处理步骤（伪代码，19 行）**：

```python
black, white, grey = list_hits.get("black", []), list_hits.get("white", []), list_hits.get("grey", [])
rule_version_ids = [r["rule_version_id"] for r in rules if r.get("enabled")]
if black:
    return _short_circuit("reject", "high", 100, list_hits, "black", rule_version_ids, thresholds)
if white:
    return _short_circuit("pass", "low", 0, list_hits, "white", rule_version_ids, thresholds)
grey_score = 30 if grey else 0
raw_score, hit_rules = grey_score, []
for rule in sorted((r for r in rules if r.get("enabled")), key=lambda x: (-x["score"], x["id"])):
    matched_groups = _eval_rule_groups(rule["conditions"]["groups"], features)
    if matched_groups:
        raw_score += int(rule["score"])
        hit_rules.append({"rule_id": rule["id"], "rule_code": rule["rule_code"], "rule_name": rule["rule_name"],
                          "rule_version_id": rule["rule_version_id"], "version": rule["version"],
                          "score": rule["score"], "matched_groups": matched_groups})
risk_score = min(100, raw_score)
decision, risk_level = _score_to_level_decision(risk_score, thresholds)
return {"decision": decision, "risk_level": risk_level, "risk_score": risk_score, "rule_score_raw": raw_score,
        "list_basis": {"black": black, "white": white, "grey": grey, "grey_score": grey_score, "short_circuit": None},
        "hit_rules": hit_rules, "rule_version_ids": rule_version_ids, "thresholds": thresholds}
```

- **数值算例（三档对齐 PRD 10.1）**：
  - 阈值：`{"review": 60, "reject": 80}`；无黑白灰名单命中。
  - 启用规则：`R1(score=30)` 命中、`R2(score=35)`、`R3(score=35)`（与 `seed.sql` 预置的前三条一致）。
  - 仅命中 `R1` → `raw=30, risk_score=30` → `pass / low`。
  - 命中 `R1 + R2` → `raw=65, risk_score=65` → `review / medium`。
  - 命中 `R1 + R2 + R3` → `raw=100, risk_score=100`（恰好封顶，仍遍历全部规则以保留 3 条证据） → `reject / high`。
- **`_short_circuit(decision, risk_level, risk_score, list_hits, which, rule_version_ids, thresholds) -> dict`**：构造短路返回——`rule_score_raw = 0`、`hit_rules = []`、`list_basis = {"black": ..., "white": ..., "grey": ..., "grey_score": 0, "short_circuit": which}`（`which ∈ {"black","white"}`）、`rule_version_ids` 为本次事件适用的启用规则版本 ID、`thresholds` 原样回填。
- **触发的错误码**：无（内部纯函数）。

---

## 4. `repositories/*` 仓储层（8 个文件）

> 统一约定：所有函数第一个参数均为 `conn`，只执行 `%s` 参数化 SQL，使用 `DictCursor`，绝不 `commit`、绝不自己开连接、绝不导入 `services`。

### 4.1 `repositories/user_repo.py`（表别名 `U=users`）

| 函数 | 一句话职责 |
| --- | --- |
| `find_by_username(conn, username)` | 登录与鉴权按用户名点查 |
| `get_by_id(conn, user_id)` | 按主键查内部账号 |
| `list_users(conn, page, page_size)` | 账号安全字段分页与总数 |
| `increment_token_version(conn, user_id)` | 登出/停用时递增令牌版本 |

- **`find_by_username(conn, username: str) -> dict | None`**：`SELECT id, username, password_hash, display_name, role, status, token_version, created_at FROM users WHERE username = %s LIMIT 1`（`uk_username` 大小写不敏感）。
- **`get_by_id(conn, user_id: int) -> dict | None`**：`SELECT id, username, display_name, role, status, token_version, created_at FROM users WHERE id = %s LIMIT 1`。
#### `user_repo.list_users`

- **签名**：`list_users(conn, page: int, page_size: int) -> tuple[list[dict], int]`
- **功能**：分页查询系统账号列表（仅返回安全展示列，不查 `password_hash` 与 `token_version`）。
- **完整 SQL**：
  - 列表 SQL：
    ```sql
    SELECT id, username, display_name, role, status, created_at
    FROM users
    ORDER BY id ASC
    LIMIT %s OFFSET %s
    ```
  - 计数 SQL：
    ```sql
    SELECT COUNT(*) AS total FROM users
    ```
- **返回**：`(rows, total)`。
- **错误码**：无（数据库异常由上层统一转为 `50002`）。
- **`increment_token_version(conn, user_id: int) -> int`**：`UPDATE users SET token_version = token_version + 1, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。

---

### 4.2 `repositories/subject_repo.py`（表别名 `B=buyers, D=devices, LH=login_history, G=ip_geo_dict`）

| 函数 | 一句话职责 |
| --- | --- |
| `find_buyer_by_no(conn, buyer_no)` | 按 `buyer_no` 点查买家 |
| `find_buyer_by_id_for_update(conn, buyer_id)` | T2 建案前串行化锁同买家行 |
| `find_device_by_no(conn, device_no)` | 按 `device_no` 点查设备 |
| `ensure_device(conn, device_no, event_time)` | T1 内补建设备并仅在新时间更晚时推进 `last_seen_at` |
| `find_ip_geo(conn, ip_int)` | 按无符号整数 IP 最长前缀查 `ip_geo_dict` |
| `latest_login_city(conn, buyer_id, event_time, current_event_id)` | 取买家除本次外最近一条登录城市 |
| `insert_login_history(conn, buyer_id, event_id, device_id, ip, login_time)` | 放行/恢复时幂等追加 `login_history`（`uk_source_event`） |
| `count_buyer_recent_events(conn, buyer_id, since_utc, until_utc)` | 画像近 1 小时事件总数与被拦截数 |
| `query_one_hop_relations(conn, buyer_id)` | 为 `API-06` 聚合买家一跳关联实体（设备/IP/地址/手机） |

- **`find_buyer_by_no(conn, buyer_no: str) -> dict | None`**：`SELECT id, buyer_no, account_name, phone, reg_ip, device_id, reg_time FROM buyers WHERE buyer_no = %s LIMIT 1`。
- **`find_buyer_by_id_for_update(conn, buyer_id: int) -> dict | None`**：`SELECT id, buyer_no FROM buyers WHERE id = %s FOR UPDATE`。
- **`find_device_by_no(conn, device_no: str) -> dict | None`**：`SELECT id, device_no, first_seen_at, last_seen_at FROM devices WHERE device_no = %s LIMIT 1`。
- **`ensure_device(conn, device_no: str, event_time: datetime) -> dict`**：
  1. `INSERT INTO devices (device_no, first_seen_at, last_seen_at) VALUES (%s, %s, %s) ON DUPLICATE KEY UPDATE last_seen_at = GREATEST(last_seen_at, VALUES(last_seen_at))`
  2. 再执行 `find_device_by_no(conn, device_no)` 返回 `id, device_no, first_seen_at, last_seen_at`。
- **`find_ip_geo(conn, ip_int: int) -> dict | None`**：`SELECT id, ip_start, ip_end, prefix_len, province, city, ip_type FROM ip_geo_dict WHERE ip_start <= %s AND ip_end >= %s ORDER BY prefix_len DESC, id ASC LIMIT 1`（`city` 为「未知」或未命中均视为未知城市）。
- **`latest_login_city(conn, buyer_id: int, event_time: datetime, current_event_id: int) -> str | None`**：分两步——① `SELECT ip FROM login_history WHERE buyer_id = %s AND (login_time < %s OR (login_time = %s AND source_event_id < %s)) AND (source_event_id IS NULL OR source_event_id <> %s) ORDER BY login_time DESC, source_event_id DESC, id DESC LIMIT 1`，无记录返回 `None`；② 将 `ip` 用 `ipaddress.IPv4Address(ip)` 转整数后调用 `find_ip_geo(conn, ip_int)`，命中返回 `row["city"]`，未命中或城市为「未知」返回 `None`。 参数依次为买家、当前事件 UTC 时间两次、当前事件 ID 两次。同秒只纳入编号更小的已成功事件，无来源编号的历史仅纳入严格早于本次的记录。
- **`insert_login_history(conn, buyer_id: int, event_id: int, device_id: int, ip: str, login_time: datetime) -> int`**：`INSERT IGNORE INTO login_history (buyer_id, source_event_id, device_id, ip, login_time) VALUES (%s, %s, %s, %s, %s)`（`login_history` 无 `city` 列；城市一律由 `ip` 经 `ip_geo_dict` 实时解析）。
- **`count_buyer_recent_events(conn, buyer_id: int, since_utc: datetime, until_utc: datetime) -> dict`**：`SELECT COUNT(*) AS event_cnt, COALESCE(SUM(CASE WHEN decision = 'reject' THEN 1 ELSE 0 END), 0) AS reject_cnt FROM risk_event WHERE user_id = %s AND event_time > %s AND event_time <= %s AND decision IS NOT NULL`。
- **`query_one_hop_relations(conn, buyer_id: int) -> dict`**：返回 `{"devices": [{"value": ...}], "ips": [...], "phones": [...], "addresses": [...], "related": [{"buyer_id", "buyer_no", "shared_type", "shared_value", "relation_count", "last_event_time"}]}`。先取本案买家的关联实体：
  - `SELECT D.device_no AS v FROM risk_event E JOIN devices D ON D.id=E.device_id WHERE E.user_id=%s UNION SELECT D.device_no FROM buyers B JOIN devices D ON D.id=B.device_id WHERE B.id=%s`；
  - `SELECT ip AS v FROM risk_event WHERE user_id=%s AND ip IS NOT NULL UNION SELECT reg_ip FROM buyers WHERE id=%s`（上两条均绑定中心买家 ID 两次）；
  - `SELECT DISTINCT E.phone AS v FROM risk_event E WHERE E.user_id = %s AND E.phone IS NOT NULL`；
  - `SELECT DISTINCT E.address AS v FROM risk_event E WHERE E.user_id = %s AND E.address IS NOT NULL`。
  再按维度查其他买家。候选为空则跳过。设备和 IP 通过 UNION ALL 同时取行为与注册，按顺序两次绑定相同的候选列表及中心 ID。手机号、地址只绑定一次。IN 仅按长度生成占位符，禁止拼接值。
  - 同设备：先用 `SELECT id FROM devices WHERE device_no IN (%s, ...)` 解析设备 ID。`WITH facts AS (SELECT B.id AS buyer_id, B.buyer_no, D.device_no AS shared_value, E.event_time AS at_time, E.id AS eid FROM risk_event E JOIN buyers B ON B.id=E.user_id JOIN devices D ON D.id=E.device_id WHERE E.device_id IN (%s, ...) AND B.id<>%s UNION ALL SELECT B.id, B.buyer_no, D.device_no, B.reg_time, NULL FROM buyers B JOIN devices D ON D.id=B.device_id WHERE B.device_id IN (%s, ...) AND B.id<>%s), ranked AS (SELECT buyer_id, buyer_no, shared_value, at_time AS last_event_time, COUNT(eid) OVER (PARTITION BY buyer_id) AS relation_count, ROW_NUMBER() OVER (PARTITION BY buyer_id ORDER BY at_time DESC, eid DESC) AS rn FROM facts) SELECT buyer_id, buyer_no, shared_value, relation_count, last_event_time FROM ranked WHERE rn=1`；
  - 同IP：`WITH facts AS (SELECT B.id AS buyer_id, B.buyer_no, E.ip AS shared_value, E.event_time AS at_time, E.id AS eid FROM risk_event E JOIN buyers B ON B.id=E.user_id WHERE E.ip IN (%s, ...) AND B.id<>%s UNION ALL SELECT B.id, B.buyer_no, B.reg_ip, B.reg_time, NULL FROM buyers B WHERE B.reg_ip IN (%s, ...) AND B.id<>%s), ranked AS (SELECT buyer_id, buyer_no, shared_value, at_time AS last_event_time, COUNT(eid) OVER (PARTITION BY buyer_id) AS relation_count, ROW_NUMBER() OVER (PARTITION BY buyer_id ORDER BY at_time DESC, eid DESC) AS rn FROM facts) SELECT buyer_id, buyer_no, shared_value, relation_count, last_event_time FROM ranked WHERE rn=1`；
  - 同手机号：`WITH ranked AS (SELECT E.user_id AS buyer_id, B.buyer_no, E.phone AS shared_value, E.event_time AS last_event_time, COUNT(*) OVER (PARTITION BY E.user_id) AS relation_count, ROW_NUMBER() OVER (PARTITION BY E.user_id ORDER BY E.event_time DESC, E.id DESC) AS rn FROM risk_event E JOIN buyers B ON B.id = E.user_id WHERE E.phone IN (%s, ...) AND E.user_id <> %s) SELECT buyer_id, buyer_no, shared_value, relation_count, last_event_time FROM ranked WHERE rn = 1`；
  - 同地址：`WITH ranked AS (SELECT E.user_id AS buyer_id, B.buyer_no, E.address AS shared_value, E.event_time AS last_event_time, COUNT(*) OVER (PARTITION BY E.user_id) AS relation_count, ROW_NUMBER() OVER (PARTITION BY E.user_id ORDER BY E.event_time DESC, E.id DESC) AS rn FROM risk_event E JOIN buyers B ON B.id = E.user_id WHERE E.address IN (%s, ...) AND E.user_id <> %s) SELECT buyer_id, buyer_no, shared_value, relation_count, last_event_time FROM ranked WHERE rn = 1`。
  每条查询每位关联买家最多一行，分别标记 `same_device / same_ip / same_phone / same_address`。取最近共享事实的完整值，同刻优先较大事件 ID。仅注册共享时以注册时间排序、事件数 0。重复注册与行为不重复建点。每个买家的共享类型数取命中维度数，关联事件数按各维度 relation_count 求和，最近时间取最大值。图谱节点和边的截取统一由 case_service 执行。

---

### 4.3 `repositories/biz_doc_repo.py`（表别名 `O=orders, CP=coupon_records, AF=after_sales`）

| 函数 | 一句话职责 |
| --- | --- |
| `find_order` / `find_order_for_update` | 按 `order_no` 点查或加锁查订单 |
| `create_order` | T1 写入 `order_create` 初始订单（`created` / `unpaid`） |
| `switch_order_status` | 将订单切入风险态（首次从 `created` 切入时记录 `pre_risk_status='created'`）或恢复 |
| `mark_order_paid` | 订单支付放行时更新 `status='paid_shipping', pay_status='paid'` |
| `cancel_reviewed_order` | 人审拦截挂起的未支付订单，保留原状态 |
| `find_coupon` / `find_coupon_for_update` / `create_coupon` / `update_coupon_status` | 优惠券单据读写与状态切换 |
| `find_after_sale` / `find_after_sale_for_update` / `create_after_sale` / `update_after_sale_status` | 售后单据读写与状态切换 |

- **`find_order` / `find_order_for_update`**：`SELECT id, order_no, buyer_id, product_name, category, amount, status, pre_risk_status, pay_status, shipping_address, shipping_phone, ordered_at, created_at, updated_at FROM orders WHERE order_no = %s [FOR UPDATE]`。
- **`create_order(conn, order_no, buyer_id, device_id, ip, product_name, category, amount, shipping_address, shipping_phone, ordered_at) -> int`**：`INSERT INTO orders (order_no, buyer_id, device_id, ip, product_name, category, amount, status, pay_status, shipping_address, shipping_phone, ordered_at) VALUES (%s, %s, %s, %s, %s, %s, %s, 'created', 'unpaid', %s, %s, %s)`（`device_id`、`ip` 为 NOT NULL，必须写入）。
- **`switch_order_status(conn, order_id: int, new_status: str, set_pre_risk: bool = False) -> int`**：
  - 首次切入风控态：`UPDATE orders SET pre_risk_status = COALESCE(pre_risk_status, 'created'), status = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s AND status = 'created'`（先写 `pre_risk_status` 再写 `status`，避免 MySQL 单表 UPDATE 按从左到右求值把新状态记成原状态；`AND status = 'created'` 保证订单已处于 `suspended` / `cancelled_by_risk` / `paid_shipping` / `completed` / `cancelled_by_user` / `closed_timeout` 时 `rowcount = 0`、不切换状态也不覆盖 `pre_risk_status`，调用方据此只记录事件级 `biz_status`）。
  - 恢复原态：`UPDATE orders SET status = %s, pre_risk_status = NULL, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`mark_order_paid(conn, order_id: int) -> int`**：`UPDATE orders SET status = 'paid_shipping', pay_status = 'paid', updated_at = UTC_TIMESTAMP(3) WHERE id = %s AND status = 'created'`。
- **`cancel_reviewed_order(conn, order_id) -> int`**：`UPDATE orders SET status = 'cancelled_by_risk', updated_at = UTC_TIMESTAMP(3) WHERE id = %s AND status = 'suspended' AND pay_status = 'unpaid' AND pre_risk_status = 'created'`。仅用于已核对本案限制的人工终止，返回受影响行数，不覆盖原态。
- **`find_coupon` / `find_coupon_for_update`**：`SELECT id, coupon_record_no, buyer_id, coupon_code, coupon_name, face_value, status, expire_at, claimed_at, updated_at FROM coupon_records WHERE coupon_record_no = %s [FOR UPDATE]`。
- **`create_coupon(conn, coupon_record_no, buyer_id, device_id, ip, coupon_code, coupon_name, face_value, expire_at, claimed_at) -> int`**：`INSERT INTO coupon_records (coupon_record_no, buyer_id, device_id, ip, coupon_code, coupon_name, face_value, status, expire_at, claimed_at) VALUES (%s, %s, %s, %s, %s, %s, %s, 'valid', %s, %s)`（列名是 `claimed_at`，不是 `received_at`；`device_id`、`ip` 为 NOT NULL）。
- **`update_coupon_status(conn, coupon_id: int, new_status: str) -> int`**：`UPDATE coupon_records SET status = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`find_after_sale` / `find_after_sale_for_update`**：`SELECT id, after_sale_no, order_id, buyer_id, refund_amount, refund_reason, shipping_address, shipping_phone, status, applied_at, updated_at FROM after_sales WHERE after_sale_no = %s [FOR UPDATE]`。
- **`create_after_sale(conn, after_sale_no, order_id, buyer_id, device_id, ip, refund_amount, refund_reason, shipping_address, shipping_phone, applied_at) -> int`**：`INSERT INTO after_sales (after_sale_no, order_id, buyer_id, device_id, ip, refund_amount, refund_reason, shipping_address, shipping_phone, status, applied_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending_process', %s)`（`device_id`、`ip` 为 NOT NULL）。
- **`update_after_sale_status(conn, after_sale_id: int, new_status: str) -> int`**：`UPDATE after_sales SET status = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。

---

### 4.4 `repositories/rule_repo.py`（表别名 `R=risk_rule, RV=rule_version, T=threshold_config`）

| 函数 | 一句话职责 |
| --- | --- |
| `list_enabled_rules(conn, event_type)` | 读取本次事件适用的启用规则及其当前生效 `rule_version.id`（排序 `score DESC, id ASC`） |
| `list_all_rules(conn, filters, page, page_size)` | 策略页规则分页列表（不含 `conditions_json`） |
| `get_rule_by_id` / `get_rule_by_code` / `get_rule_for_update` | 单条规则点查与加锁 |
| `insert_rule` / `update_rule` / `toggle_rule` | 规则新建、乐观锁编辑与启停更新 |
| `insert_rule_version` / `list_rule_versions` / `get_rule_version` | 规则不可变版本快照读写 |
| `get_thresholds` / `get_thresholds_for_update` / `update_thresholds` | 全局阈值单行读取与乐观锁更新 |
| `count_pending_cases(conn)` | 阈值变更记录 `pending_case_baseline` |

- **`list_enabled_rules(conn, event_type)`**：`SELECT R.id, R.rule_code, R.rule_name, R.event_type, R.conditions_json, R.score, R.enabled, R.version, RV.id AS rule_version_id FROM risk_rule R JOIN rule_version RV ON RV.rule_id = R.id AND RV.version = R.version WHERE R.enabled = 1 AND R.event_type IN ('all', %s) ORDER BY R.score DESC, R.id ASC`。本函数返回的行里 `conditions_json` 仍是 JSON 字符串；按 `evaluate` 入参约定，调用方（`ingest_service` / `simulate_service`）须先 `json.loads(r["conditions_json"])` 生成 `conditions` 键再传入求值（`rule_repo` 本身不解析）。
- **`list_all_rules(conn, filters, page, page_size)`**：动态拼接白名单条件（`keyword` 以 `%s` 模糊匹配 `rule_code`/`rule_name`、`event_type`、`enabled`），主查询 `SELECT id, rule_code, rule_name, event_type, score, enabled, version, created_by, updated_by, created_at, updated_at FROM risk_rule WHERE <动态条件> ORDER BY enabled DESC, score DESC, id ASC LIMIT %s OFFSET %s`（列表不返回 `conditions_json`）；同条件计数 `SELECT COUNT(*) AS total FROM risk_rule WHERE <相同动态条件>`。
- **`get_rule_by_id(conn, rule_id)`**：`SELECT R.id, R.rule_code, R.rule_name, R.event_type, R.conditions_json, R.score, R.enabled, R.version, R.created_by, R.updated_by, R.created_at, R.updated_at, RV.id AS rule_version_id FROM risk_rule R LEFT JOIN rule_version RV ON RV.rule_id = R.id AND RV.version = R.version WHERE R.id = %s`。不按启用状态过滤。保留主记录以区分规则不存在与当前版本快照缺失。`rule_version_id` 仅供内部求值使用，规则详情按 `RuleItem` 输出。
- **`get_rule_for_update`**：`SELECT id, rule_code, rule_name, event_type, conditions_json, score, enabled, version, created_by, updated_by, created_at, updated_at FROM risk_rule WHERE id = %s FOR UPDATE`。
- **`get_rule_by_code`**：`SELECT id, rule_code, rule_name, event_type, conditions_json, score, enabled, version, created_by, updated_by, created_at, updated_at FROM risk_rule WHERE rule_code = %s LIMIT 1`。
- **`insert_rule`**：`INSERT INTO risk_rule (rule_code, rule_name, event_type, conditions_json, score, enabled, version, created_by, updated_by) VALUES (%s, %s, %s, %s, %s, 1, 1, %s, %s)`。
- **`update_rule(conn, rule_id, expected_version, rule_name, event_type, conditions_json, score, updated_by) -> int`**：`UPDATE risk_rule SET rule_name = %s, event_type = %s, conditions_json = %s, score = %s, version = version + 1, updated_by = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s AND version = %s`（返回 `rowcount`，`0` 用于 `40006`）。
- **`toggle_rule(conn, id, enabled, updated_by)`**：`UPDATE risk_rule SET enabled = %s, version = version + 1, updated_by = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`insert_rule_version`**：`INSERT INTO rule_version (rule_id, rule_code, rule_name, event_type, version, change_type, conditions_json, score, enabled, change_reason, verify_method, user_id, username_snapshot) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)`。
- **`list_rule_versions`**：`SELECT id, rule_id, rule_code, rule_name, event_type, version, change_type, conditions_json, score, enabled, change_reason, verify_method, user_id, username_snapshot, created_at FROM rule_version WHERE rule_id = %s ORDER BY version DESC LIMIT %s OFFSET %s`。
- **`get_rule_version`**：按 `id` 点查 `rule_version` 全列。
- **`get_thresholds` / `get_thresholds_for_update`**：`SELECT T.id, T.review_threshold, T.reject_threshold, T.version, T.change_reason, T.verify_method, T.pending_case_baseline, T.updated_by, U.display_name AS updated_by_name, T.updated_at FROM threshold_config T LEFT JOIN users U ON U.id = T.updated_by WHERE T.id = 1 [FOR UPDATE]`。
- **`update_thresholds`**：`UPDATE threshold_config SET review_threshold = %s, reject_threshold = %s, version = version + 1, change_reason = %s, verify_method = %s, pending_case_baseline = %s, updated_by = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = 1 AND version = %s`。
- **`count_pending_cases`**：`SELECT COUNT(*) AS cnt FROM risk_case WHERE status IN ('pending_review', 'reviewing')`。

---

### 4.5 `repositories/list_repo.py`（表别名 `L=list_entry`）

| 函数 | 一句话职责 |
| --- | --- |
| `find_list_entry` / `find_list_entry_for_update` | 按唯一键 `(dimension, value, list_type)` 查询或加锁 |
| `get_list_entry_by_id_for_update` | 按主键加锁（编辑/移出/确认移出） |
| `list_entries` | 名单分页筛选，读时派生 `effective_status` |
| `insert_list_entry` / `reactivate_list_entry` / `update_list_entry` / `remove_list_entry` | 名单四态写操作（无物理删除） |
| `find_active_entries_for_subjects` | 按五维主体批量查生效名单（判定与黑名单确认共用） |
| `list_entries_for_import_check` | 批量导入步骤④按排序后的唯一键批量加锁检查 |

- **`find_list_entry` / `find_list_entry_for_update`**：`SELECT id, list_type, dimension, value, reason, expire_at, status, created_by, created_at, removed_by, removed_at, remove_reason, updated_at FROM list_entry WHERE dimension = %s AND value = %s AND list_type = %s [FOR UPDATE]`。
- **`get_list_entry_by_id_for_update`**：`SELECT id, list_type, dimension, value, reason, expire_at, status, created_by, created_at, removed_by, removed_at, remove_reason, updated_at FROM list_entry WHERE id = %s FOR UPDATE`。
- **`list_entries`**：读时派生表达式：
  `CASE WHEN L.status = 'removed' THEN 'removed' WHEN L.expire_at IS NOT NULL AND L.expire_at <= %s THEN 'expired' ELSE 'active' END AS effective_status`，支持 `list_type`、`dimension`、`effective_status`、`keyword`（`L.value LIKE %s`），`ORDER BY L.created_at DESC, L.id DESC LIMIT %s OFFSET %s`。
- **`insert_list_entry`**：`INSERT INTO list_entry (list_type, dimension, value, reason, expire_at, status, created_by) VALUES (%s, %s, %s, %s, %s, 'active', %s)`。
- **`reactivate_list_entry`**：`UPDATE list_entry SET status = 'active', reason = %s, expire_at = %s, created_by = %s, created_at = UTC_TIMESTAMP(3), removed_by = NULL, removed_at = NULL, remove_reason = NULL, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`update_list_entry`**：`UPDATE list_entry SET reason = %s, expire_at = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`remove_list_entry`**：`UPDATE list_entry SET status = 'removed', removed_by = %s, removed_at = UTC_TIMESTAMP(3), remove_reason = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`find_active_entries_for_subjects(conn, subjects: list[tuple[str, str]], now_utc: datetime)`**：对去重后的 `(dimension, value)` 列表构造参数化 `OR` / `IN` 查询，固定条件 `status = 'active' AND (expire_at IS NULL OR expire_at > %s)`。
- **`list_entries_for_import_check(conn, keys: list[tuple[str, str, str]])`**：按 `(dimension, value, list_type)` 升序排序后执行 `SELECT id, dimension, value, list_type, status, expire_at FROM list_entry WHERE (dimension, value, list_type) IN ((%s, %s, %s), ...) FOR UPDATE`（按 `len(keys)` 动态展开占位组，值一律走 `%s`）。

---

### 4.6 `repositories/event_repo.py`（表别名 `E=risk_event, EH=event_hits, B=buyers, O=orders, AF=after_sales, G=ip_geo_dict`）

#### 基础读写函数
- **`insert_event_t1(conn, row)`**：`INSERT INTO risk_event (event_no, request_hash, event_type, user_id, device_id, ip, phone, address, event_time, biz_no, subject_amount, raw_request_json, current_decision, biz_status, degraded) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, 'normal', 0)`（`raw_request_json`、`subject_amount`、`ip` 为 NOT NULL 必须写入；`phone`、`address` 用于手机号/地址特征与证据展示；唯一键 `uk_event_no` 冲突时原样抛 `pymysql.IntegrityError`）。
- **`find_event_by_no(conn, event_no)`**：`SELECT id, event_no, request_hash, event_type, user_id, device_id, ip, event_time, biz_no, subject_amount, decision, current_decision, risk_score, rule_score_raw, risk_level, degraded, fault_type, case_id, case_created, biz_status, biz_updated_at, judge_ms, judged_at FROM risk_event WHERE event_no = %s LIMIT 1`。
- **`claim_event_for_fallback(conn, event_id)`**：`SELECT id, event_no, event_type, user_id, device_id, ip, event_time, biz_no, decision, current_decision, risk_score, rule_score_raw, risk_level, degraded, fault_type, case_id, case_created, biz_status, judge_ms FROM risk_event WHERE id = %s FOR UPDATE`。
- **`update_event_decision_t2(conn, event_id, decision, risk_score, rule_score_raw, risk_level, feature_snapshot, list_basis, hit_detail, rule_version_ids, thresholds, judge_ms, case_id, case_created, current_decision, biz_status) -> int`**：`UPDATE risk_event SET decision = %s, risk_score = %s, rule_score_raw = %s, risk_level = %s, feature_snapshot = %s, list_basis = %s, hit_detail = %s, rule_version_ids = %s, thresholds = %s, degraded = 0, fault_type = NULL, judge_ms = %s, fallback_ms = NULL, judged_at = UTC_TIMESTAMP(3), case_id = %s, case_created = %s, current_decision = %s, biz_status = %s, biz_updated_at = UTC_TIMESTAMP(3) WHERE id = %s AND decision IS NULL`（JSON 参数由调用方 `json.dumps(..., ensure_ascii=False)`；返回 `rowcount`，`0` 表示已被判定，调用方按幂等返回而不覆盖）。
- **`update_event_fallback_t3(conn, event_id, decision, risk_level, degraded, fault_type, fallback_ms, case_id, case_created, current_decision, biz_status) -> int`**：`UPDATE risk_event SET decision = %s, risk_score = NULL, rule_score_raw = NULL, risk_level = %s, degraded = %s, fault_type = %s, fallback_ms = %s, judged_at = UTC_TIMESTAMP(3), case_id = %s, case_created = %s, current_decision = %s, biz_status = %s, biz_updated_at = UTC_TIMESTAMP(3) WHERE id = %s AND decision IS NULL`（T3 专用：`judge_ms` 保持 NULL、`feature_snapshot`/`hit_detail` 等证据列保持 NULL；返回 `rowcount`，`0` 表示已被判定、不得覆盖）。
- **`list_sample_events(conn, event_type, keyword, page, page_size) -> tuple[list[dict], int]`**：`SELECT E.id AS sample_id, E.event_no AS sample_event_no, E.event_type, E.event_time, E.decision, E.risk_score, E.risk_level, E.feature_snapshot AS features FROM risk_event E JOIN buyers B ON B.id = E.user_id WHERE E.decision IS NOT NULL AND E.feature_snapshot IS NOT NULL AND (%s IS NULL OR E.event_type = %s) AND (%s IS NULL OR E.event_no LIKE %s OR B.buyer_no LIKE %s) ORDER BY E.event_time DESC, E.id DESC LIMIT %s OFFSET %s`；同条件计数 `SELECT COUNT(*) AS total FROM risk_event E JOIN buyers B ON B.id = E.user_id WHERE E.decision IS NOT NULL AND E.feature_snapshot IS NOT NULL AND (%s IS NULL OR E.event_type = %s) AND (%s IS NULL OR E.event_no LIKE %s OR B.buyer_no LIKE %s)`（`keyword` 为空传 `None`，用 `%%` 包裹后传参由 service 处理）。
- **`insert_event_hit(conn, event_id, rule_id, rule_code, rule_name, rule_version_id, score, matched_groups, event_time) -> int`**：`INSERT INTO event_hits (event_id, rule_id, rule_code, rule_name, rule_version_id, score, matched_groups, event_time) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)`（`event_hits` 没有 `version` 列，版本由 `rule_version_id` 关联；`matched_groups` 传 `json.dumps(...)`）。
- **`update_event_biz_status(conn, event_id: int, biz_status: str) -> int`**：`UPDATE risk_event SET biz_status = %s, biz_updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`update_event_current_decision(conn, event_id: int, current_decision: str) -> int`**：`UPDATE risk_event SET current_decision = %s WHERE id = %s`。
- **`list_events_by_case(conn, case_id: int) -> list[dict]`**：`SELECT id, event_no, event_type, user_id, device_id, ip, phone, address, event_time, biz_no, subject_amount, raw_request_json, decision, risk_score, rule_score_raw, risk_level, feature_snapshot, list_basis, hit_detail, rule_version_ids, thresholds, degraded, fault_type, judge_ms, fallback_ms, judged_at, case_id, case_created, current_decision, biz_status, biz_updated_at FROM risk_event WHERE case_id = %s ORDER BY event_time ASC, id ASC`。
- **`list_biz_events(conn, biz_no: str, event_type: str) -> list[dict]`**：`SELECT id, event_no, biz_no, event_type, current_decision, biz_status FROM risk_event WHERE biz_no = %s AND event_type = %s AND biz_status IN ('suspended', 'blocked') ORDER BY id ASC`（供恢复前检查同单其他未解除事件）。

#### `collect_features(conn, event: dict, deadline_mono: float) -> dict[str, Any]`（14 项特征逐项可执行 SQL）

> 所有窗口均以业务事件时间 `t = event["event_time"]`（UTC）为基准，使用 `(t - 窗口, t]` 闭右端包含本次事件（T1 已提交），**不按 `decision` 过滤**；每次查询前检查 `remaining_ms = int((deadline_mono - time.monotonic()) * 1000)`，若 `<= 0` 直接抛超时异常进入 T3，否则 `set_session_max_execution_time(conn, min(1000, remaining_ms))`；结束后在 `finally` 置回 `0`。买家注册 IP 统一使用 **`buyers.reg_ip`**。

| # | 特征 key | 可执行 SQL（`%s` 参数） | 缺省值 | 依赖索引 |
| --- | --- | --- | --- | --- |
| 1 | `user_reg_age_hours` | `SELECT GREATEST(0, TIMESTAMPDIFF(HOUR, B.reg_time, %s)) AS v FROM buyers B WHERE B.id = %s` | `0` | `PRIMARY` |
| 2 | `same_device_reg_users_24h` | `SELECT COUNT(*) AS v FROM buyers B WHERE B.device_id = %s AND B.reg_time > %s AND B.reg_time <= %s` | `1` | `idx_device_reg_time` |
| 3 | `same_ip_reg_users_24h` | `SELECT COUNT(*) AS v FROM buyers B WHERE B.reg_ip = %s AND B.reg_time > %s AND B.reg_time <= %s` | `1` | `idx_reg_ip_reg_time` |
| 4 | `same_device_coupon_cnt_1h` | `SELECT COUNT(*) AS v FROM risk_event E WHERE E.device_id = %s AND E.event_type = 'coupon_receive' AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_device_time` |
| 5 | `same_ip_coupon_cnt_1h` | `SELECT COUNT(*) AS v FROM risk_event E WHERE E.ip = %s AND E.event_type = 'coupon_receive' AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_ip_time` |
| 6 | `same_user_coupon_cnt_1h` | `SELECT COUNT(*) AS v FROM risk_event E WHERE E.user_id = %s AND E.event_type = 'coupon_receive' AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_user_type_time` |
| 7 | `same_device_order_cnt_1h` | `SELECT COUNT(*) AS v FROM risk_event E WHERE E.device_id = %s AND E.event_type = 'order_create' AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_device_time` |
| 8 | `same_user_unpaid_order_cnt_24h` | `SELECT COUNT(*) AS v FROM orders O WHERE O.buyer_id = %s AND O.status = 'created' AND O.created_at > %s AND O.created_at <= %s` | `0` | `idx_buyer_status_created` |
| 9 | `same_user_login_ip_city_diff` | 本次 IP 城市由 `subject_repo.find_ip_geo(conn, ip_int)` 解析，上次城市由 `subject_repo.latest_login_city(conn, buyer_id, event_time, event_id)` 解析：两城市均非空、均不为「未知」且不相等 → `True`，否则 `False` | `False` | `idx_buyer_login_time`、`idx_ip_range` |
| 10 | `same_user_order_pay_cnt_1h` | `SELECT COUNT(*) AS v FROM risk_event E WHERE E.user_id = %s AND E.event_type = 'order_pay' AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_user_type_time` |
| 11 | `same_address_refund_users_30d` | `SELECT COUNT(DISTINCT E.user_id) AS v FROM risk_event E WHERE E.address = %s AND E.event_type = 'after_sale_apply' AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_address_time` |
| 12 | `same_phone_refund_rate_24h` | 分子：`SELECT COUNT(*) AS c FROM risk_event E WHERE E.phone = %s AND E.event_type = 'after_sale_apply' AND E.event_time > %s AND E.event_time <= %s`（24h）；分母：`SELECT COUNT(*) AS c FROM orders O WHERE O.shipping_phone = %s AND O.created_at > %s AND O.created_at <= %s`（30d）；分母 `0` → `0.0`，否则 `round(num / den, 2)` | `0.0` | `idx_phone_time` / `idx_shipping_phone` |
| 13 | `same_user_high_value_refund_cnt_7d` | `SELECT COUNT(*) AS v FROM risk_event E WHERE E.user_id = %s AND E.event_type = 'after_sale_apply' AND E.subject_amount >= 1000.00 AND E.event_time > %s AND E.event_time <= %s` | `0` | `idx_user_type_time` |
| 14 | `is_proxy_or_idc_ip` | 复用 `subject_repo.find_ip_geo(conn, ip_int)` → `row is not None and row["ip_type"] in ("proxy", "idc")` | `False` | `idx_ip_range` |

#### 大盘与降级监控聚合 SQL（`API-17` / `API-18`）
- **`get_dashboard_event_metrics(conn, start_utc, end_utc)`**：`SELECT COUNT(*) AS event_count, COALESCE(SUM(CASE WHEN decision = 'reject' THEN 1 ELSE 0 END), 0) AS reject_count, COALESCE(SUM(CASE WHEN risk_level = 'low' THEN 1 ELSE 0 END), 0) AS low_cnt, COALESCE(SUM(CASE WHEN risk_level = 'medium' THEN 1 ELSE 0 END), 0) AS medium_cnt, COALESCE(SUM(CASE WHEN risk_level = 'high' THEN 1 ELSE 0 END), 0) AS high_cnt FROM risk_event WHERE decision IS NOT NULL AND event_time >= %s AND event_time <= %s`。
- **`get_dashboard_recovered_amount(conn, start_utc, end_utc)`**：`SELECT COALESCE(SUM(E.subject_amount), 0.00) AS amt FROM risk_event E LEFT JOIN risk_case C ON C.id = E.case_id WHERE E.current_decision = 'reject' AND E.event_time >= %s AND E.event_time <= %s AND (E.case_id IS NULL OR C.status NOT IN ('pending_review', 'reviewing'))`。
- **`get_dashboard_trend(conn, start_utc, end_utc, granularity)`**：`granularity` 经白名单映射为 `DATE_FORMAT` 模板（`today` → `%H:00`、`7d` / `30d` → `%Y-%m-%d`，均按北京时间 `DATE_ADD(event_time, INTERVAL 8 HOUR)`）；完整 SQL：`SELECT DATE_FORMAT(DATE_ADD(E.event_time, INTERVAL 8 HOUR), %s) AS bucket, COUNT(*) AS event_count, COALESCE(SUM(CASE WHEN E.decision = 'reject' THEN 1 ELSE 0 END), 0) AS reject_count FROM risk_event E WHERE E.decision IS NOT NULL AND E.event_time >= %s AND E.event_time <= %s GROUP BY bucket ORDER BY bucket ASC`（模板来自服务层常量，不拼用户输入）。
- **`get_dashboard_rule_top10(conn, start_utc, end_utc)`**：`SELECT rule_id, MAX(rule_code) AS rule_code, MAX(rule_name) AS rule_name, COUNT(*) AS hit_count FROM event_hits WHERE event_time >= %s AND event_time <= %s GROUP BY rule_id ORDER BY hit_count DESC, rule_id ASC LIMIT 10`。
- **`list_recent_judged_events(conn, limit=20)`**：`SELECT E.id AS event_id, E.event_no, E.event_time, E.event_type, B.buyer_no, E.risk_score, E.decision, E.degraded FROM risk_event E JOIN buyers B ON B.id = E.user_id WHERE E.decision IS NOT NULL ORDER BY E.event_time DESC, E.id DESC LIMIT %s`。
- **`count_degrade_pass(conn, start_utc, end_utc)`**：`SELECT COUNT(*) AS cnt FROM risk_event WHERE degraded = 1 AND decision IS NOT NULL AND event_time >= %s AND event_time <= %s`。
#### `event_repo.list_degrade_events`

- **签名**：`list_degrade_events(conn, start_utc, end_utc, event_no: str | None, fault_type: str | None, fallback_action: str | None, page: int, page_size: int) -> tuple[list[dict], int]`
- **功能**：按时间区间、事件号（精确）、故障类型与降级动作分页查询降级事件（已删除原 `event_type` 筛选，不返回 `judge_ms` / `fallback_ms`）。
- **完整 SQL**：
  - 列表 SQL：
    ```sql
    SELECT E.id AS event_id,
           E.event_no,
           E.event_time,
           E.event_type,
           B.buyer_no,
           E.fault_type,
           CASE WHEN E.degraded = 1 THEN 'fail_open' ELSE 'fail_closed' END AS fallback_action,
           E.degraded,
           E.decision,
           C.id AS case_id,
           C.case_no
    FROM risk_event E
    LEFT JOIN buyers B ON B.id = E.buyer_id
    LEFT JOIN risk_case C ON C.id = E.case_id
    WHERE E.fault_type IS NOT NULL
      AND E.decision IS NOT NULL
      AND E.event_time >= %s
      AND E.event_time <= %s
      AND (%s IS NULL OR E.event_no = %s)
      AND (%s IS NULL OR E.fault_type = %s)
      AND (
            %s IS NULL
         OR (%s = 'fail_open' AND E.degraded = 1)
         OR (%s = 'fail_closed' AND E.fault_type IS NOT NULL AND E.degraded = 0)
      )
    ORDER BY E.event_time DESC, E.id DESC
    LIMIT %s OFFSET %s
    ```
  - 计数 SQL：使用与列表 SQL 完全相同的 `WHERE` 子句执行 `SELECT COUNT(*) AS total FROM risk_event E WHERE ...`。
- **返回**：`(rows, total)`。
- **错误码**：无（数据库异常由上层统一转为 `50002`）。

---

### 4.7 `repositories/case_repo.py`（表别名 `C=risk_case, CA=case_actions, RB=recovery_batches, RI=recovery_items`）

| 函数 | 一句话职责 |
| --- | --- |
| `find_case` / `find_case_for_update` | 按 `case_no` 点查或加锁查案件 |
| `list_cases` / `count_cases_by_status` | 工作台队列筛选分页与各状态计数 |
| `insert_case` / `find_merge_candidate_for_update` / `append_event_to_case` | T2/T3 建案与 1 小时左闭右开合并窗口查询 |
| `claim_case` / `release_case` / `update_case_status` | 认领抢锁、释放锁与状态/结论更新 |
| `insert_case_action` / `find_case_action` / `find_action_by_id_for_update` / `list_case_actions` | 案件动作流水与幂等查询 |
| `update_blacklist_confirm` / `has_pending_blacklist_confirm` | 黑名单确认快照更新与归档前置检查 |
| `insert_recovery_batch` / `find_recovery_batch` / `find_recovery_batch_for_update` / `finish_recovery_batch` / `has_unfinished_recovery_batch` | 恢复批次读写与归档前置检查 |
| `insert_recovery_item` / `list_recovery_items` / `find_recovery_item_by_object` / `update_recovery_item` | 恢复明细读写 |

- **`find_case` / `find_case_for_update`**：`SELECT id, case_no, buyer_id, event_type, source, status, current_round, risk_level, risk_score, event_count, first_event_time, last_event_time, claimed_by, claimed_at, original_conclusion, final_conclusion, closed_at, last_reopen_by, last_reopen_reason, last_reopened_at, archived_at, archived_by, created_at, updated_at FROM risk_case WHERE case_no = %s [FOR UPDATE]`。
- **`find_merge_candidate_for_update(conn, buyer_id, event_type, event_time)`**：`SELECT id, case_no, risk_level, risk_score, event_count, first_event_time, last_event_time, claimed_by FROM risk_case WHERE buyer_id = %s AND event_type = %s AND source = 'system_review' AND status IN ('pending_review', 'reviewing') AND first_event_time <= %s AND %s < DATE_ADD(first_event_time, INTERVAL 1 HOUR) ORDER BY first_event_time DESC, id ASC LIMIT 1 FOR UPDATE`。
- **`append_event_to_case(conn, case_id, new_risk_level, new_risk_score, event_time)`**：`UPDATE risk_case SET event_count = event_count + 1, risk_level = %s, risk_score = %s, last_event_time = GREATEST(last_event_time, %s), updated_at = UTC_TIMESTAMP(3) WHERE id = %s`（调用方保留原 `claimed_by`）。
- **`claim_case(conn, case_no, round_no, user_id)`**：`UPDATE risk_case SET status = 'reviewing', claimed_by = %s, claimed_at = UTC_TIMESTAMP(3), updated_at = UTC_TIMESTAMP(3) WHERE case_no = %s AND status = 'pending_review' AND current_round = %s`。
- **`release_case(conn, case_no, round_no, user_id)`**：`UPDATE risk_case SET status = 'pending_review', claimed_by = NULL, claimed_at = NULL, updated_at = UTC_TIMESTAMP(3) WHERE case_no = %s AND status = 'reviewing' AND current_round = %s AND claimed_by = %s`。
- **`has_pending_blacklist_confirm(conn, case_id)`**：`SELECT 1 FROM case_actions WHERE case_id = %s AND blacklist_confirm_status = 'pending' LIMIT 1`。
- **`has_unfinished_recovery_batch(conn, case_id)`**：`SELECT 1 FROM recovery_batches RB JOIN case_actions CA ON CA.id = RB.case_action_id WHERE CA.case_id = %s AND RB.finished_at IS NULL LIMIT 1`。
- **`find_case_action(conn, case_id, round_no, action_type)`**：`SELECT id, case_id, round_no, action_type, conclusion, reason, blacklist_targets, blacklist_confirm_status, blacklist_confirm_result, blacklist_confirm_by, blacklist_confirmed_at, before_state, after_state, user_id, created_at FROM case_actions WHERE case_id = %s AND round_no = %s AND action_type = %s LIMIT 1`。
- **`find_recovery_batch_for_update(conn, case_action_id)`**：`SELECT id, batch_no, case_action_id, overall_result, total_count, recovered_count, not_required_count, failed_count, initiated_by, created_at, finished_at FROM recovery_batches WHERE case_action_id = %s FOR UPDATE`。
- **`finish_recovery_batch(conn, batch_id, overall, recovered, not_required, failed)`**：`UPDATE recovery_batches SET overall_result = %s, recovered_count = %s, not_required_count = %s, failed_count = %s, finished_at = UTC_TIMESTAMP(3), updated_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`list_cases(conn, filters, page, page_size) -> tuple[list[dict], int]`**：按 `api-contract API-05` 组装白名单条件（`quick_view` / `status` / `source` / `risk_level` / `event_type` / `keyword` / `trigger_time_start` / `trigger_time_end`）。列表 SQL：`SELECT C.id AS case_id, C.case_no, C.buyer_id, B.buyer_no, C.event_type, C.source, C.status, C.current_round, C.risk_level, C.risk_score, C.event_count, C.first_event_time, C.last_event_time, C.claimed_by, U.display_name AS claimed_by_name, C.original_conclusion, C.final_conclusion FROM risk_case C JOIN buyers B ON B.id = C.buyer_id LEFT JOIN users U ON U.id = C.claimed_by WHERE <动态条件> ORDER BY C.created_at DESC, C.id DESC LIMIT %s OFFSET %s`；计数 SQL：`SELECT COUNT(*) AS total FROM risk_case C JOIN buyers B ON B.id = C.buyer_id WHERE <相同动态条件>`。动态条件仅由白名单片段与 `%s` 占位组成：`C.status IN (%s, ...)`（按枚举数量展开）、`C.source = %s`、`C.risk_level = %s`、`C.event_type = %s`、`(C.case_no LIKE %s OR B.buyer_no LIKE %s)`、`C.last_event_time >= %s`、`C.last_event_time <= %s`、`my_reviewing` 加 `C.claimed_by = %s AND C.status = 'reviewing'`；默认 `status` 为 `pending_review, reviewing, resolved`（`quick_view='all'` 才含 `archived`）。
- **`count_cases_by_status(conn, filters) -> dict`**：沿用 `list_cases` 的非状态筛选条件，`SELECT SUM(CASE WHEN C.status = 'pending_review' THEN 1 ELSE 0 END) AS pending_review, SUM(CASE WHEN C.status = 'reviewing' THEN 1 ELSE 0 END) AS reviewing, SUM(CASE WHEN C.status = 'resolved' THEN 1 ELSE 0 END) AS resolved, SUM(CASE WHEN C.status = 'archived' THEN 1 ELSE 0 END) AS archived, COUNT(*) AS all_cnt FROM risk_case C JOIN buyers B ON B.id = C.buyer_id WHERE <动态条件>`；返回键 `pending_review, reviewing, resolved, archived, all`（`all` 取 `all_cnt`，空表时 `COALESCE(..., 0)`）。
- **`find_case_by_id(conn, case_id: int) -> dict | None`**：`SELECT id, case_no, buyer_id, event_type, source, status, current_round, risk_level, risk_score, event_count, first_event_time, last_event_time, claimed_by, original_conclusion, final_conclusion FROM risk_case WHERE id = %s LIMIT 1`。
- **`count_pending_review_cases(conn) -> int`**：`SELECT COUNT(*) AS cnt FROM risk_case WHERE status = 'pending_review'`（大盘指标 `pending_case_count` 专用，只数待审、不含审核中；与阈值基线用的 `rule_repo.count_pending_cases` 区分）。
- **`count_auto_reject_cases(conn, start_utc: datetime, end_utc: datetime) -> int`**：`SELECT COUNT(*) AS cnt FROM risk_case WHERE source = 'system_auto_reject' AND created_at >= %s AND created_at <= %s`（大盘 `auto_reject_count` 专用）。
- **`insert_case(conn, case_no, buyer_id, event_type, source, status, risk_level, risk_score, event_count, first_event_time, last_event_time, original_conclusion, final_conclusion, closed_at) -> int`**：`INSERT INTO risk_case (case_no, buyer_id, event_type, source, status, current_round, risk_level, risk_score, event_count, first_event_time, last_event_time, original_conclusion, final_conclusion, closed_at) VALUES (%s, %s, %s, %s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s)`（`reject` 自动拦截案 `status='resolved'`、`closed_at` 传当前 UTC；`review` 待审案 `status='pending_review'`、`closed_at` 传 `NULL`；返回 `lastrowid`）。
- **`update_case_status(conn, case_id: int, new_status: str, fields: dict | None = None) -> int`**：`UPDATE risk_case SET status = %s<, 白名单列 = %s 依次追加>, updated_at = UTC_TIMESTAMP(3) WHERE id = %s`；`fields` 仅允许键 `current_round, original_conclusion, final_conclusion, closed_at, last_reopen_by, last_reopen_reason, last_reopened_at, archived_at, archived_by, claimed_by, claimed_at`，出现其他键直接 `raise ValueError`（列名来自白名单，值走 `%s`）。
- **`insert_case_action(conn, case_id, round_no, action_type, conclusion, blacklist_targets, user_id, username_snapshot, reason, before_state, after_state, blacklist_confirm_status, blacklist_confirm_result) -> int`**：`INSERT INTO case_actions (case_id, round_no, action_type, conclusion, blacklist_targets, user_id, username_snapshot, reason, before_state, after_state, blacklist_confirm_status, blacklist_confirm_result) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)`（JSON 参数由调用方 `json.dumps(..., ensure_ascii=False)` 传入）。
- **`find_action_by_id_for_update(conn, action_id: int) -> dict | None`**：`SELECT id, case_id, round_no, action_type, conclusion, reason, blacklist_targets, blacklist_confirm_status, blacklist_confirm_result, blacklist_confirm_by, blacklist_confirmed_at, before_state, after_state, user_id, username_snapshot, created_at FROM case_actions WHERE id = %s FOR UPDATE`。
- **`list_case_actions(conn, case_id: int) -> list[dict]`**：`SELECT id, case_id, round_no, action_type, conclusion, reason, blacklist_targets, blacklist_confirm_status, blacklist_confirm_result, blacklist_confirm_by, blacklist_confirmed_at, before_state, after_state, user_id, username_snapshot, created_at FROM case_actions WHERE case_id = %s ORDER BY created_at ASC, id ASC`。
- **`update_blacklist_confirm(conn, action_id: int, status: str, result_json: str, confirm_by: int) -> int`**：`UPDATE case_actions SET blacklist_confirm_status = %s, blacklist_confirm_result = %s, blacklist_confirm_by = %s, blacklist_confirmed_at = UTC_TIMESTAMP(3) WHERE id = %s`。
- **`insert_recovery_batch(conn, batch_no, case_id, case_action_id, total_count, initiated_by) -> int`**：`INSERT INTO recovery_batches (batch_no, case_id, case_action_id, total_count, recovered_count, not_required_count, failed_count, initiated_by) VALUES (%s, %s, %s, %s, 0, 0, 0, %s)`（`overall_result`、`finished_at` 留 `NULL` 表示未收尾）。
- **`find_recovery_batch(conn, batch_no: str) -> dict | None`**：`SELECT id, batch_no, case_id, case_action_id, overall_result, total_count, recovered_count, not_required_count, failed_count, initiated_by, finished_at, created_at FROM recovery_batches WHERE batch_no = %s LIMIT 1`。
- **`insert_recovery_item(conn, batch_id, event_id, object_type, object_no) -> int`**：`INSERT INTO recovery_items (batch_id, event_id, object_type, object_no) VALUES (%s, %s, %s, %s)`。
- **`list_recovery_items(conn, batch_id: int) -> list[dict]`**：`SELECT id, batch_id, event_id, object_type, object_no, result, reason, processed_at, created_at FROM recovery_items WHERE batch_id = %s ORDER BY id ASC`。
- **`find_recovery_item_by_object(conn, batch_id, object_type, object_no) -> dict | None`**：`SELECT id, batch_id, event_id, object_type, object_no, result, reason, processed_at FROM recovery_items WHERE batch_id = %s AND object_type = %s AND object_no = %s LIMIT 1`。
- **`update_recovery_item(conn, item_id: int, result: str, reason: str | None) -> int`**：`UPDATE recovery_items SET result = %s, reason = %s, processed_at = UTC_TIMESTAMP(3) WHERE id = %s AND result IS NULL`（`AND result IS NULL` 保证已完成项不被覆盖）。

---

### 4.8 `repositories/audit_repo.py`（表别名 `AH=audit_head, AL=audit_log`）

| 函数 | 一句话职责 |
| --- | --- |
| `lock_audit_head(conn)` | 串行锁定审计链头（`WHERE id = 1 FOR UPDATE`） |
| `update_audit_head(conn, last_seq, last_hash)` | 更新链头最新序号与摘要 |
| `insert_audit_log(conn, row)` | 追加写单条不可篡改审计记录 |
| `list_audit_logs(conn, filters, page, page_size)` | 审计日志中心分页筛选（严格只读） |
| `get_audit_log(conn, audit_id)` | 查询单条审计详情（含前后快照与哈希） |
| `list_audit_by_object(conn, object_type, object_id, page, page_size)` | 案件/规则审计轨迹时间线，升序分页，返回 `(rows, total)` |
| `iter_audit_chain(conn, after_seq, batch_size)` | 验链分批顺序扫描 |

- **`lock_audit_head(conn)`**：`SELECT id, last_seq, last_hash, updated_at FROM audit_head WHERE id = 1 FOR UPDATE`。
- **`update_audit_head(conn, last_seq, last_hash)`**：`UPDATE audit_head SET last_seq = %s, last_hash = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = 1`。
- **`insert_audit_log(conn, row)`**：`INSERT INTO audit_log (chain_seq, prev_hash, record_hash, action_type, user_id, username_snapshot, object_type, object_id, before_json, after_json, reason, request_id, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)`。
- **`list_audit_logs(conn, filters, page, page_size)`**：支持 `action_type`、`operator`（`username_snapshot LIKE %s`）、`object_id`（`object_id LIKE %s`）、`start_time` / `end_time`，`ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s`。
- **`get_audit_log(conn, audit_id)`**：`SELECT id, chain_seq, prev_hash, record_hash, action_type, user_id, username_snapshot, object_type, object_id, before_json, after_json, reason, request_id, created_at FROM audit_log WHERE id = %s LIMIT 1`。
- **`list_audit_by_object(conn, object_type, object_id, page, page_size)`**：同一连接、同一只读快照先执行 `SELECT COUNT(*) AS total FROM audit_log WHERE object_type = %s AND object_id = %s`，再执行 `SELECT id, chain_seq, action_type, user_id, username_snapshot, object_type, object_id, before_json, after_json, reason, request_id, created_at FROM audit_log WHERE object_type = %s AND object_id = %s ORDER BY created_at ASC, id ASC LIMIT %s OFFSET %s`。 末两个参数依次为 `page_size` 和 `(page - 1) * page_size`。返回 `(rows, total)`，越界页保留实际总数。全局审计列表仍按时间、ID 倒序。
- **`iter_audit_chain(conn, after_seq, batch_size=500)`**：`SELECT id, chain_seq, prev_hash, record_hash, action_type, user_id, username_snapshot, object_type, object_id, before_json, after_json, reason, request_id, created_at FROM audit_log WHERE chain_seq > %s ORDER BY chain_seq ASC LIMIT %s`。

---

## 5. 依赖清单、自检表与偏差记录

### 5.1 第三方依赖清单（本层涉及）
- `fastapi` / `pydantic`（v2） / `pymysql` / `DBUtils`（`PooledDB`） / `PyJWT` / `bcrypt` / Python 3.11 标准库（`dataclasses`, `datetime`, `decimal`, `hashlib`, `ipaddress`, `json`, `os`, `re`, `secrets`, `time`, `weakref`, `contextlib`）。

### 5.2 自检表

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

### 5.3 与上游文档的偏差 / 缺口 / 自行定稿项

| 编号 | 位置 | 冲突点 / 缺口 | 本文件取值 / 定稿 | 依据 |
| --- | --- | --- | --- | --- |
| D-01 | `domain/hash_util.py` vs `module-design §2.6` / `api-contract API-04` | `module-design §2.6` 字段简表未涵盖 `login_channel`、`coupon_code`、`coupon_name`、`expire_at`、`product_name`、`category`、`pay_method`、`refund_reason`；且 `API-04` 实为 `shipping_phone`/`shipping_address`/`pay_amount` | `REQUEST_HASH_FIELDS` 纳入 `API-04` 除 `simulate_fault` 外全部公共与专属字段（并将 `shipping_phone`→`phone`、`shipping_address`→`address`、`pay_amount`→`amount` 归一化），按 ASCII 升序 JSON 计算 SHA-256 | 防止同 `event_no` 重放时篡改 `pay_method`/`expire_at`/`product_name` 却误判为同摘要重放 |
| D-02 | `repositories/case_repo.py` vs `api-contract API-13` | `api-contract API-13` 处理步骤写作 `blacklist_confirm_by`，响应模型 `BlacklistConfirmView` 写作 `blacklist_confirmed_by` | 已核对 `schema.sql`：`case_actions` 的列名为 `blacklist_confirm_by`，仓储层 SQL 使用该列名；接口响应序列化层映射为 `blacklist_confirmed_by` | 保证 SQL 可执行且响应严格对齐契约 |
| D-03 | `core/database.py` | `PooledDB` 使用自定义 `creator=_create_raw_conn` | 在 `_create_raw_conn` 内显式绑定 `read_timeout=DB_READ_TIMEOUT_SECONDS` 与 `SET time_zone = '+00:00'`；不做自定义连接年龄淘汰（`PooledDB` 包装层导致元数据 key 不一致且依赖私有属性），探活与到次重建交给 `PooledDB(ping=1, maxusage=POOL_MAX_USAGE)`，`POOL_RECYCLE_SECONDS` 仅保留为配置项对齐总纲 §11 | 同步池化连接下可靠传递超时与时区，避免每次借连接误判过期而反复重建 |
