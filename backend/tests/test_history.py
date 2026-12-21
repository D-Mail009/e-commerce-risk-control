"""显式启用的 5000 条 HTTP 历史回放，始终使用独立临时实例。"""

import os
import subprocess
import sys

import pymysql
import pytest

from isolated_mysql import isolated_mysql
from test_browser import ROOT, serve


@pytest.mark.skipif(os.getenv("TEST_HISTORY") != "1", reason="未启用历史回放")
def test_history():
    api = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"]
    with isolated_mysql() as settings:
        env = dict(os.environ, **{key: str(value) for key, value in settings.items()})
        env.update(DEMO_PASSWORD="123456", FAULT_INJECT_ENABLED="true")
        with serve(api, ROOT / "backend", 8000, env):
            for args in (["--history", "5000", "--fixture", "demo"],
                         ["--scenario", "fault", "--fault", "timeout"]):
                subprocess.run([sys.executable, "-B", "scripts/simulate_events.py", *args],
                               cwd=ROOT, env=env, timeout=600, check=True)
        with pymysql.connect(host="127.0.0.1", port=settings["DB_PORT"], user=settings["DB_USER"],
                             password=settings["DB_PASSWORD"], database=settings["DB_NAME"]) as conn:
            with conn.cursor() as cursor:
                cursor.execute("""SELECT COUNT(*),COUNT(decision),MAX(judge_ms),AVG(judge_ms),
                    SUM(fault_type IS NOT NULL),SUM(degraded),COUNT(feature_snapshot) FROM risk_event""")
                total, decided, maximum, mean, faults, opened, features = cursor.fetchone()
                print(f"总事件 {total}，最大判定 {maximum} ms，平均判定 {mean} ms")
                assert total == decided == 5089 and features == total - 2
                assert maximum <= 3000 and faults == 2 and opened == 1
                cursor.execute("SELECT COUNT(*) FROM login_history")
                assert cursor.fetchone()[0] == 1001
