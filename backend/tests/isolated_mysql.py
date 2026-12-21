"""只在随机端口和新建的临时数据目录运行。完全忽略开发库配置。"""

import os
import secrets
import shutil
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pymysql

from sql.init_db import EXPECTED_ROWS, EXPECTED_TABLE_COUNT, replace_placeholders, split_sql

SQL = Path(__file__).resolve().parents[2] / "sql"


def _prepare(conn):
    ddl = split_sql((SQL / "schema.sql").read_text(encoding="utf-8-sig"))
    tables = [stmt for stmt in ddl if stmt.startswith("CREATE TABLE ")]
    inserts = split_sql(replace_placeholders((SQL / "seed.sql").read_text(encoding="utf-8-sig")))
    assert len(tables) == EXPECTED_TABLE_COUNT
    assert all(stmt.startswith("INSERT INTO ") for stmt in inserts)
    with conn.cursor() as cursor:
        cursor.execute("CREATE DATABASE phase1 CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
        conn.select_db("phase1")
        cursor.execute("SET time_zone = '+00:00'")
        for stmt in tables + inserts:
            cursor.execute(stmt)
        for table, count in EXPECTED_ROWS:
            cursor.execute("SELECT COUNT(*) FROM " + table)  # 表名只取自静态初始化清单
            assert cursor.fetchone()[0] == count
    conn.commit()


@contextmanager
def isolated_mysql():
    server = shutil.which("mysqld")
    if not server:
        raise RuntimeError("集成测试需要 PATH 中的 MySQL 8.0 mysqld")
    with TemporaryDirectory(prefix="risk-mysql-") as folder:
        root = Path(folder)
        base = [server, "--no-defaults", "--datadir=" + str(root / "data"),
                "--log-error=" + str(root / "mysql.log"), "--mysqlx=OFF", "--skip-log-bin"]
        subprocess.run([*base, "--initialize-insecure"], check=True, timeout=90)
        password = secrets.token_hex(24)
        startup = root / "startup.sql"
        startup.write_text("ALTER USER 'root'@'localhost' IDENTIFIED BY '" + password + "';\n",
                           encoding="ascii")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        process = subprocess.Popen([*base, "--bind-address=127.0.0.1", "--port=" + str(port),
                                    "--init-file=" + str(startup)])
        try:
            for _ in range(150):
                if process.poll() is not None:
                    raise RuntimeError("临时 MySQL 启动失败")
                try:
                    conn = pymysql.connect(host="127.0.0.1", port=port, user="root",
                                           password=password, connect_timeout=1)
                    break
                except pymysql.OperationalError:
                    time.sleep(.2)
            else:
                raise RuntimeError("等待临时 MySQL 超时")
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT @@datadir")
                    if not os.path.samefile(cursor.fetchone()[0], root / "data"):
                        raise RuntimeError("临时数据目录不匹配")
                try:
                    _prepare(conn)
                    yield dict(DB_HOST="127.0.0.1", DB_PORT=port, DB_USER="root",
                               DB_PASSWORD=password, DB_NAME="phase1", JWT_SECRET=secrets.token_hex(32))
                finally:
                    with conn.cursor() as cursor:
                        cursor.execute("SHUTDOWN")
                    process.wait(timeout=30)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
