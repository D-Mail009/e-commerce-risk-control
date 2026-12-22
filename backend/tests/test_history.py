"""显式启用的 5000 条 HTTP 历史回放，始终使用独立临时实例。"""

import json
import os
import subprocess
import sys
from time import perf_counter
from urllib.request import Request, urlopen

import pymysql
import pytest

from isolated_mysql import isolated_mysql
from test_browser import ROOT, free_port, serve


def check_workbench(port):
    base = f"http://127.0.0.1:{port}/api/"
    login = json.dumps(dict(username="reviewer_a", password="123456")).encode()
    with urlopen(Request(base + "auth/login", login, {"Content-Type": "application/json"}), timeout=10) as res:
        token = json.load(res)["data"]["token"]

    def get(path):
        with urlopen(Request(base + path, headers={"Authorization": "Bearer " + token}), timeout=10) as res:
            data = json.load(res)
            assert data["code"] == 0
            return data["data"]

    merged = get("cases?keyword=-REVIEW")["list"][0]
    cluster = get("cases?keyword=-G0")["list"][0]
    for path, limit in (("cases", 500), ("cases/" + merged["case_no"], 1000), ("cases/" + cluster["case_no"], 1000)):
        times = []
        for _ in range(20):
            start = perf_counter()
            data = get(path)
            times.append((perf_counter() - start) * 1000)
        p95 = sorted(times)[18]
        print(f"{path} P95={p95:.1f}ms", flush=True)
        assert p95 <= limit
        if path == "cases":
            assert len(data["list"]) == 20
        elif path.endswith(merged["case_no"]):
            assert len(data["events"]) == 20
        else:
            assert len(data["graph"]["nodes"]) == 20 and data["graph"]["truncated"]
            assert len({e["relation_type"] for e in data["graph"]["edges"]}) == 4


@pytest.mark.skipif(os.getenv("TEST_HISTORY") != "1", reason="未启用历史回放")
def test_history():
    port = free_port()
    api = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)]
    with isolated_mysql() as settings:
        env = dict(os.environ, **{key: str(value) for key, value in settings.items()})
        env.update(DEMO_PASSWORD="123456", DEMO_REVIEWER_PASSWORD="123456",
                   DEMO_API_PORT=str(port), FAULT_INJECT_ENABLED="true")
        with serve(api, ROOT / "backend", port, env):
            for args in (["--history", "5000", "--fixture", "demo"],
                         ["--scenario", "fault", "--fault", "timeout"]):
                subprocess.run([sys.executable, "-B", "scripts/simulate_events.py", *args],
                               cwd=ROOT, env=env, timeout=600, check=True)
            check_workbench(port)
        with pymysql.connect(host="127.0.0.1", port=settings["DB_PORT"], user=settings["DB_USER"],
                             password=settings["DB_PASSWORD"], database=settings["DB_NAME"]) as conn:
            with conn.cursor() as cursor:
                cursor.execute("""SELECT COUNT(*),COUNT(decision),MAX(judge_ms),AVG(judge_ms),
                    SUM(fault_type IS NOT NULL),SUM(degraded),COUNT(feature_snapshot) FROM risk_event""")
                total, decided, maximum, mean, faults, opened, features = cursor.fetchone()
                print(f"总事件 {total}，最大判定 {maximum} ms，平均判定 {mean} ms", flush=True)
                assert total == decided == 5089 and features == total - 2
                assert maximum <= 3000 and faults == 2 and opened == 1
                cursor.execute("SELECT COUNT(*) FROM login_history")
                assert cursor.fetchone()[0] == 1001
                cursor.execute("""SELECT COUNT(*), SUM(event_count) FROM risk_case
                    WHERE event_type='coupon_receive' AND source='system_review' AND event_count=20""")
                assert cursor.fetchone() == (1, 20)
                cursor.execute("""SELECT COUNT(*) FROM risk_case c JOIN case_actions a ON a.case_id=c.id
                    WHERE c.status='resolved' AND c.event_type='order_create' AND a.action_type='manual_dispose'
                    AND a.conclusion='manual_pass'""")
                assert cursor.fetchone()[0] == 1
                cursor.execute("""SELECT COUNT(*) FROM risk_event
                    WHERE decision IS NOT NULL AND fault_type IS NULL AND JSON_LENGTH(feature_snapshot)<>14""")
                assert cursor.fetchone()[0] == 0
