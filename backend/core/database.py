from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock, local
from typing import Any

import pymysql
from dbutils.pooled_db import PooledDB

from core import config
from core.exceptions import BizError

_pool: PooledDB | None = None
_pool_lock = Lock()
_tx_state = local()


def _create_raw_conn() -> pymysql.connections.Connection:
    conn = pymysql.connect(
        host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER,
        password=config.DB_PASSWORD, database=config.DB_NAME, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor, autocommit=False,
        connect_timeout=3, read_timeout=config.DB_READ_TIMEOUT_SECONDS, write_timeout=3,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute("SET time_zone = '+00:00'")
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        return conn
    except BaseException:
        conn.close()
        raise


# 自定义工厂也要向 DBUtils 声明驱动的线程安全级别和断线异常。
_create_raw_conn.threadsafety = pymysql.threadsafety
_create_raw_conn.dbapi = pymysql


def init_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = PooledDB(
                creator=_create_raw_conn, maxconnections=config.POOL_MAX_CONNECTIONS,
                mincached=config.POOL_MIN_CACHED, maxcached=config.POOL_MAX_CONNECTIONS,
                maxusage=config.POOL_MAX_USAGE, blocking=True, ping=1,
            )


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


def get_connection() -> Any:
    if _pool is None:
        init_pool()
    return _pool.connection()


@contextmanager
def read_connection() -> Iterator[Any]:
    try:
        conn = get_connection()
        try:
            yield conn
        finally:
            conn.close()
    except pymysql.MySQLError:
        raise BizError(50002) from None


@contextmanager
def write_transaction() -> Iterator[Any]:
    # 唯一键等业务冲突在业务层内部先处理，剩余数据库异常统一转译。
    try:
        with transaction() as conn:
            yield conn
    except pymysql.MySQLError:
        raise BizError(50002) from None


@contextmanager
def transaction() -> Iterator[Any]:
    if getattr(_tx_state, "in_tx", False):
        raise RuntimeError("禁止嵌套事务")
    conn = get_connection()
    _tx_state.in_tx = True
    try:
        conn.begin()
        yield conn
        conn.commit()
    except BaseException as original:
        try:
            conn.rollback()
        except pymysql.MySQLError:
            # 断线时 rollback 也可能失败，保留最初的业务或数据库异常。
            original.add_note("数据库回滚失败")
        raise
    finally:
        _tx_state.in_tx = False
        conn.close()


def query_one(conn: Any, sql: str, params: tuple | list = ()) -> dict | None:
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def query_all(conn: Any, sql: str, params: tuple | list = ()) -> list[dict]:
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return list(cursor.fetchall())


def execute(conn: Any, sql: str, params: tuple | list = ()) -> int:
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.rowcount


def execute_insert(conn: Any, sql: str, params: tuple | list | dict = ()) -> int:
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        return int(cursor.lastrowid)


def set_session_max_execution_time(conn: Any, timeout_ms: int) -> None:
    execute(conn, "SET SESSION max_execution_time = %s", (max(0, int(timeout_ms)),))
