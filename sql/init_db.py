"""演示库初始化脚本：建库 -> 执行 schema.sql -> 替换占位符并执行 seed.sql -> 校验。"""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sys

import bcrypt
import pymysql

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
EXPECTED_TABLE_COUNT = 20
EXPECTED_ROWS = [
    ("users", 4), ("risk_rule", 5), ("rule_version", 5), ("threshold_config", 1),
    ("list_entry", 6), ("ip_geo_dict", 20), ("audit_head", 1),
]
PLACEHOLDER_BCRYPT = "{{BCRYPT_123456}}"
PLACEHOLDER_EXPIRE = "{{EXPIRE_GREY_30D}}"
MYSQL_ERROR_HINTS = {
    1044: "当前数据库账号缺少建库或访问权限",
    1045: "数据库账号或密码错误，拒绝连接",
    2003: "无法连接数据库服务，请确认 MySQL 已启动且端口正确",
    2005: "数据库主机地址无法解析",
}


def fail(message: str) -> None:
    print(f"错误：{message}", file=sys.stderr)
    sys.exit(1)


def _err_info(exc: pymysql.MySQLError) -> tuple[int | None, str]:
    code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
    msg = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
    return code, msg


def load_env() -> dict:
    host = os.environ.get("DB_HOST", "127.0.0.1").strip()
    if host.lower() not in LOCAL_HOSTS:
        fail(f"安全护栏拦截：DB_HOST={host} 不是本地回环地址（仅允许 127.0.0.1 / localhost / ::1）")
    port_raw = os.environ.get("DB_PORT", "3306").strip()
    if not port_raw.isdigit() or not (1 <= int(port_raw) <= 65535):
        fail(f"DB_PORT 无效：{port_raw}（需为 1~65535 的整数）")
    db_name = os.environ.get("DB_NAME", "risk_control").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", db_name):
        fail(f"DB_NAME 不合法：{db_name}（仅允许字母、数字与下划线）")
    db_user = os.environ.get("DB_USER", "").strip()
    if not db_user:
        fail("缺少必填环境变量 DB_USER，请先设置数据库用户名")
    return {
        "host": host, "port": int(port_raw), "db_name": db_name,
        "user": db_user, "password": os.environ.get("DB_PASSWORD", ""),
    }


def split_sql(text: str) -> list[str]:
    statements: list[str] = []
    buf: list[str] = []
    state, i, length = "NORMAL", 0, len(text)
    while i < length:
        ch, nxt = text[i], (text[i + 1] if i + 1 < length else "")
        if state == "NORMAL":
            if ch == "-" and nxt == "-" and (i + 2 >= length or text[i + 2] in " \t\r\n"):
                state, i = "LINE_COMMENT", i + 2
            elif ch == "#":
                state, i = "LINE_COMMENT", i + 1
            elif ch == "/" and nxt == "*":
                state, i = "BLOCK_COMMENT", i + 2
            elif ch in ("'", '"', "`"):
                state = {"'": "SINGLE_QUOTE", '"': "DOUBLE_QUOTE", "`": "BACKTICK"}[ch]
                buf.append(ch)
                i += 1
            elif ch == ";":
                stmt = "".join(buf).strip()
                if stmt:
                    statements.append(stmt)
                buf.clear()
                i += 1
            else:
                buf.append(ch)
                i += 1
        elif state in ("SINGLE_QUOTE", "DOUBLE_QUOTE"):
            quote = "'" if state == "SINGLE_QUOTE" else '"'
            if ch == "\\":
                buf.append(ch)
                if i + 1 < length:
                    buf.append(text[i + 1])
                    i += 2
                else:
                    i += 1
            elif ch == quote:
                buf.append(ch)
                if nxt == quote:
                    buf.append(nxt)
                    i += 2
                else:
                    state, i = "NORMAL", i + 1
            else:
                buf.append(ch)
                i += 1
        elif state == "BACKTICK":
            buf.append(ch)
            if ch == "`" and nxt == "`":
                buf.append(nxt)
                i += 2
            elif ch == "`":
                state, i = "NORMAL", i + 1
            else:
                i += 1
        elif state == "LINE_COMMENT":
            if ch == "\n":
                buf.append("\n")
                state = "NORMAL"
            i += 1
        elif state == "BLOCK_COMMENT":
            if ch == "*" and nxt == "/":
                buf.append(" ")
                state, i = "NORMAL", i + 2
            else:
                i += 1
    if state in ("SINGLE_QUOTE", "DOUBLE_QUOTE", "BACKTICK", "BLOCK_COMMENT"):
        raise ValueError(f"SQL 文件存在未闭合的语法状态：{state}")
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def replace_placeholders(sql_text: str) -> str:
    pw_hash = bcrypt.hashpw(b"123456", bcrypt.gensalt()).decode("ascii")
    beijing = timezone(timedelta(hours=8))
    now = datetime.now(beijing)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    markers = {
        "{{GREY_CREATED}}": now,
        PLACEHOLDER_EXPIRE: midnight + timedelta(days=31, milliseconds=-1),
        "{{OLD_GREY_CREATED}}": midnight - timedelta(days=31),
        "{{OLD_GREY_EXPIRE}}": midnight - timedelta(milliseconds=1),
    }
    rendered = sql_text.replace(PLACEHOLDER_BCRYPT, pw_hash)
    for marker, local_time in markers.items():
        utc = local_time.astimezone(timezone.utc)
        rendered = rendered.replace(marker, utc.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3])
    leftovers = re.findall(r"\{\{.*?\}\}", rendered, re.DOTALL)
    if leftovers:
        fail(f"seed.sql 仍残留未替换的占位符：{leftovers[0][:60]}")
    return rendered


def execute_statements(conn, cursor, statements: list[str], label: str) -> None:
    stmt = ""
    try:
        for stmt in statements:
            cursor.execute(stmt)
        conn.commit()
    except pymysql.MySQLError as exc:
        conn.rollback()
        preview = " ".join(stmt.splitlines())[:120]
        code, msg = _err_info(exc)
        fail(f"执行 {label} 失败（错误码 {code or '未知'}）：{preview} | {msg}")


def main() -> None:
    cfg = load_env()
    base_dir = Path(__file__).resolve().parent
    schema_path, seed_path = base_dir / "schema.sql", base_dir / "seed.sql"
    for path in (schema_path, seed_path):
        if not path.is_file():
            fail(f"未找到初始化文件：{path}")
    conn = cursor = None
    try:
        try:
            conn = pymysql.connect(
                host=cfg["host"], port=cfg["port"], user=cfg["user"],
                password=cfg["password"], charset="utf8mb4", autocommit=False,
            )
        except pymysql.MySQLError as exc:
            code, _ = _err_info(exc)
            fail(f"连接数据库失败（错误码 {code or '未知'}）：{MYSQL_ERROR_HINTS.get(code, '请检查 MySQL 服务状态、网络与环境变量配置')}")
        cursor = conn.cursor()
        db_name = cfg["db_name"]
        try:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            conn.select_db(db_name)
        except pymysql.MySQLError as exc:
            code, _ = _err_info(exc)
            fail(f"准备数据库 {db_name} 失败（错误码 {code or '未知'}）：{MYSQL_ERROR_HINTS.get(code, '建库或切库失败，请检查账号权限')}")
        try:
            schema_stmts = split_sql(schema_path.read_text(encoding="utf-8-sig"))
            execute_statements(conn, cursor, schema_stmts, "schema.sql")
            seed_rendered = replace_placeholders(seed_path.read_text(encoding="utf-8-sig"))
            seed_stmts = split_sql(seed_rendered)
            execute_statements(conn, cursor, seed_stmts, "seed.sql")
        except ValueError as exc:
            fail(f"解析 SQL 文件失败：{exc}")
        cursor.execute("SHOW TABLES")
        table_count = len(cursor.fetchall())
        print(f"数据表校验：期望={EXPECTED_TABLE_COUNT} 实际={table_count}")
        mismatches = [] if table_count == EXPECTED_TABLE_COUNT else [f"表总数 期望 {EXPECTED_TABLE_COUNT} 实际 {table_count}"]
        total_rows = 0
        for table, expected in EXPECTED_ROWS:
            cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
            actual = int(cursor.fetchone()[0])
            total_rows += actual
            print(f"{table:<18} 期望={expected:<4} 实际={actual:<4}")
            if actual != expected:
                mismatches.append(f"{table} 期望 {expected} 实际 {actual}")
        if mismatches:
            fail("初始化校验未通过：" + "；".join(mismatches))
        print(f"初始化完成：库={db_name}，共 {table_count} 张表、{total_rows} 行预置数据。下一步：cd backend && uvicorn main:app --host 127.0.0.1 --port 8000")
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    main()