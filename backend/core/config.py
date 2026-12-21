import os


def _get_env_int(key: str, default: int) -> int:
    value = os.environ.get(key, "").strip()
    try:
        return int(value) if value else default
    except ValueError:
        raise RuntimeError(f"环境变量 {key} 必须是整数") from None


def _get_env_bool(key: str, default: bool) -> bool:
    value = os.environ.get(key, "").strip().lower()
    if not value:
        return default
    if value in ("true", "1", "yes"):
        return True
    if value in ("false", "0", "no"):
        return False
    raise RuntimeError(f"环境变量 {key} 必须是布尔值")


DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = _get_env_int("DB_PORT", 3306)
DB_NAME = os.environ.get("DB_NAME", "risk_control")
DB_USER = os.environ.get("DB_USER", "").strip()
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
JWT_SECRET = os.environ.get("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_SECONDS = _get_env_int("JWT_EXPIRE_SECONDS", 28800)
POOL_MAX_CONNECTIONS = _get_env_int("POOL_MAX_CONNECTIONS", 10)
POOL_MIN_CACHED = _get_env_int("POOL_MIN_CACHED", 2)
POOL_RECYCLE_SECONDS = _get_env_int("POOL_RECYCLE_SECONDS", 3600)
POOL_MAX_USAGE = _get_env_int("POOL_MAX_USAGE", 1000)
DB_READ_TIMEOUT_SECONDS = _get_env_int("DB_READ_TIMEOUT_SECONDS", 1)
DECISION_BUDGET_MS = _get_env_int("DECISION_BUDGET_MS", 3000)
FAULT_INJECT_ENABLED = _get_env_bool("FAULT_INJECT_ENABLED", False)
FEATURE_WINDOWS = ("1h", "24h", "7d", "30d")
MERGE_WINDOW_MINUTES = 60
GREY_DEFAULT_DAYS = 30
GRAPH_MAX_NODES = 20
AUDIT_RETENTION_DAYS = 1095


def validate_startup_config() -> None:
    if len(JWT_SECRET.strip()) < 16:
        raise RuntimeError("环境变量 JWT_SECRET 缺失或长度不足 16 位")
    if not DB_USER:
        raise RuntimeError("环境变量 DB_USER 缺失，请先设置数据库用户名")
    if not 1 <= DB_PORT <= 65535:
        raise RuntimeError("DB_PORT 必须在 1 到 65535 之间")
    if (not 0 <= POOL_MIN_CACHED <= POOL_MAX_CONNECTIONS
            or POOL_MAX_CONNECTIONS < 1 or POOL_MAX_USAGE < 1):
        raise RuntimeError("连接池容量、缓存或使用次数配置非法")
    if DB_READ_TIMEOUT_SECONDS < 1 or DECISION_BUDGET_MS < 500 or JWT_EXPIRE_SECONDS < 60:
        raise RuntimeError("数据库读超时、判定预算或令牌有效期配置非法")
