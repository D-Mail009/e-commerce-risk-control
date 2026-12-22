import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import config, database as db
from isolated_mysql import isolated_mysql
from main import create_app
from services import audit_service

pytestmark = pytest.mark.skipif(os.getenv("TEST_MYSQL") != "1", reason="未启用独立 MySQL 集成测试")


@pytest.fixture(scope="module")
def client():
    with isolated_mysql() as settings, pytest.MonkeyPatch.context() as patch:
        for key, value in settings.items():
            patch.setattr(config, key, value)
        patch.setattr(config, "FAULT_INJECT_ENABLED", False)
        with TestClient(create_app()) as http:
            http.roles = {}
            for role in ("admin", "strategist", "reviewer"):
                body = {"username": role + "_a", "password": "123456"}
                data = http.post("/api/auth/login", json=body).json()["data"]
                http.roles[role] = {"Authorization": "Bearer " + data["token"]}
            yield http


def call(client, method, path, body=None, code=0, role="strategist", **kwargs):
    response = client.request(method, "/api" + path, json=body, headers=client.roles[role], **kwargs)
    result = response.json()
    assert result["request_id"] == response.headers["X-Request-Id"]
    assert result["code"] == code, result
    return result["data"]


@pytest.mark.parametrize("method,path,allowed", [
    ("GET", "/rules", "strategist"),
    ("GET", "/rules/1", "strategist"),
    ("POST", "/rules", "strategist"),
    ("PUT", "/rules/1", "strategist"),
    ("POST", "/rules/1/toggle", "strategist"),
    ("GET", "/rules/1/versions", "strategist"),
    ("GET", "/thresholds", "strategist"),
    ("PUT", "/thresholds", "strategist"),
    ("GET", "/lists", "strategist"),
    ("POST", "/lists", "strategist"),
    ("PUT", "/lists/1", "strategist"),
    ("POST", "/lists/1/remove", "strategist"),
    ("POST", "/lists/import", "strategist"),
    ("GET", "/lists/import-template", "strategist"),
    ("GET", "/audit-logs", "admin"),
    ("GET", "/audit-logs/1", "admin"),
    ("GET", "/audit-logs/verify", "admin"),
])
def test_access_control(client, method, path, allowed):
    # 即使请求体缺失，也应先完成身份和角色校验。
    response = client.request(method, "/api" + path)
    assert response.status_code == 401 and response.json()["code"] == 30101
    for role, headers in client.roles.items():
        if role != allowed:
            response = client.request(method, "/api" + path, headers=headers)
            assert response.status_code == 403 and response.json()["code"] == 30201


def test_ingest_roles_and_case_sensitive_event_no(client):
    event = fixture_data("ROLES", "history", 1)[0]
    response = client.post("/api/events/ingest", json=event)
    assert response.status_code == 401 and response.json()["code"] == 30101
    first = call(client, "POST", "/events/ingest", event, role="reviewer")
    assert not first["idempotent_replay"]
    replay = call(client, "POST", "/events/ingest", event, role="strategist")
    assert replay == dict(first, idempotent_replay=True)
    other = ingest(client, dict(event, event_no=event["event_no"].lower()))
    assert other["event_id"] != first["event_id"] and not other["idempotent_replay"]


def test_audit(client):
    def verify():
        return call(client, "GET", "/audit-logs/verify", role="admin")

    def append(index):
        with db.transaction() as conn:
            user = SimpleNamespace(id=3, username="strategist_a")
            return audit_service.append_audit(conn, "rule_change", user, "rule", "TEST", None,
                {"nested": [{"token": "hidden", "phone": "13812345678", "address": "private"}]},
                "测试", "request_" + str(index))

    call(client, "GET", "/audit-logs", code=30201)
    initial = verify()
    assert initial["valid"]
    offset = initial["checked_count"]
    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(append, range(8)))
    assert verify()["checked_count"] == offset + 8
    item = call(client, "GET", "/audit-logs/" + str(ids[0]), role="admin")
    assert item["after_json"]["nested"] == [{"token": "***", "phone": "138****5678", "address": "***"}]
    assert call(client, "GET", "/audit-logs?operator=strat&object_id=TEST&page=9", role="admin")["total"] == 8
    trail = audit_service.list_object_audit("rule", "TEST", 1, 8)["list"]
    assert sorted(row["chain_seq"] for row in trail) == list(range(offset + 1, offset + 9))
    with pytest.MonkeyPatch.context() as patch:
        source = audit_service.audit_repo.iter_audit_chain
        def altered(*args):
            rows = source(*args)
            for row in rows:
                if row["chain_seq"] == offset + 3:
                    row["reason"] = "changed"
            return rows
        patch.setattr(audit_service.audit_repo, "iter_audit_chain", altered)
        assert verify()["first_bad_seq"] == offset + 3


def test_rule_lifecycle(client):
    call(client, "GET", "/rules", code=30201, role="admin")
    call(client, "GET", "/rules?enabled=2", code=10001)
    assert "conditions" not in call(client, "GET", "/rules?enabled=1")["list"][0]
    meta = dict(change_reason="测试即时生效", verify_method="experience")
    rule = dict(meta, rule_name="风控测试", event_type="login", score=30,
                conditions=call(client, "GET", "/rules/1")["conditions"])
    create = dict(rule, rule_code="R-TEST")
    call(client, "POST", "/rules", dict(create, score=True), 10003)
    call(client, "POST", "/rules", dict(create, conditions={"groups": []}), 10003)
    result = call(client, "POST", "/rules", create)
    call(client, "POST", "/rules", create, 20006)
    path = "/rules/" + str(result["rule_id"])
    assert result["enabled"] and result["version"] == 1
    edit = dict(rule, score=45, version=1)
    assert call(client, "PUT", path, edit)["version"] == 2
    assert call(client, "PUT", path, edit, 40006) == dict(your_version=1, latest_version=2)
    call(client, "POST", path + "/toggle", dict(meta, enabled=1), 10002)
    for replay in (False, True):
        data = call(client, "POST", path + "/toggle", dict(meta, enabled=False))
        assert data["idempotent_replay"] is replay and data["version"] == 3
    versions = call(client, "GET", path + "/versions")["list"]
    assert [v["change_type"] for v in versions] == ["toggle", "edit", "create"]
    params = call(client, "GET", "/thresholds")
    change = dict(meta, version=params["version"], review_threshold=60, reject_threshold=80)
    call(client, "PUT", "/thresholds", dict(change, review_threshold=80), 10003)
    assert call(client, "PUT", "/thresholds", change)["version"] == params["version"] + 1
    call(client, "PUT", "/thresholds", change, 40006)
    assert call(client, "GET", "/audit-logs/verify", role="admin")["valid"]


def test_merge_boundary_and_rollback(client, monkeypatch):
    from repositories import event_repo
    events = fixture_data("MERGE", "review20")
    first = ingest(client, events[0])
    second = dict(events[1], event_time="2026-12-21 16:59:59")
    assert ingest(client, second)["case_id"] == first["case_id"]
    third = dict(events[2], event_time="2026-12-21 17:00:00")
    assert ingest(client, third)["case_id"] != first["case_id"]

    def fail(*args):
        raise RuntimeError("故障")

    # 在写命中证据时失败，已追加的案件计数和单据挂起必须一并回滚。
    monkeypatch.setattr(event_repo, "insert_event_hit", fail)
    result = ingest(client, events[4])
    assert result["degraded"] and result["fault_type"] == "exception" and result["case_no"] is None
    with db.read_connection() as conn:
        assert db.query_one(conn, "SELECT event_count FROM risk_case WHERE id=%s",
                            (first["case_id"],))["event_count"] == 2
        assert db.query_one(conn, "SELECT status FROM coupon_records WHERE coupon_record_no=%s",
                            (result["biz_no"],))["status"] == "valid"


def test_duplicate_while_pending(client, monkeypatch):
    from threading import Event
    from services import ingest_service
    event = fixture_data("RACE", "coupon")[0]
    entered, release = Event(), Event()
    decide = ingest_service._decide

    def pause(row):
        entered.set()
        assert release.wait(5)
        decide(row)

    monkeypatch.setattr(ingest_service, "_decide", pause)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(ingest, client, event)
        try:
            assert entered.wait(5)
            ingest(client, event, 40003)
            ingest(client, dict(event, device_id="D-ROLLBACK"), 20001)
        finally:
            release.set()
        original = pending.result()
    replay = ingest(client, dict(event, face_value="150", simulate_fault="exception"))
    assert replay == dict(original, idempotent_replay=True)
    ingest(client, dict(event, user_id="MISSING-BUYER"), 20001)
    ingest(client, dict(event, event_no="other-number"), 10001)
    with db.read_connection() as conn:
        assert not db.query_one(conn, "SELECT id FROM devices WHERE device_no='D-ROLLBACK'")
        assert not db.query_one(conn, "SELECT id FROM risk_event WHERE event_no='other-number'")


@pytest.mark.parametrize("fault", ["timeout", "exception"])
def test_fallbacks(client, monkeypatch, fault):
    events = fixture_data("FAULT-" + fault.upper(), "history", 5)
    monkeypatch.setattr(config, "FAULT_INJECT_ENABLED", True)
    for index, event in enumerate(events):
        data = ingest(client, dict(event, simulate_fault=fault))
        assert data["risk_score"] is None and data["fault_type"] == fault
        assert data["degraded"] is (index < 3)
        assert data["case_created"] is (index >= 3)
        assert data["decision"] == ("pass" if index < 3 else "review")
        assert ingest(client, event) == dict(data, idempotent_replay=True)
    with db.read_connection() as conn:
        order = db.query_one(conn, "SELECT status,pre_risk_status FROM orders WHERE order_no=%s",
                             (events[2]["order_no"],))
        assert order == dict(status="suspended", pre_risk_status="created")
        assert db.query_one(conn, "SELECT status FROM after_sales WHERE after_sale_no=%s",
                            (events[-1]["after_sale_no"],))["status"] == "suspended"


def test_failed_fallback(client, monkeypatch):
    from repositories import event_repo
    event = fixture_data("FAILED", "shared")[0]
    monkeypatch.setattr(config, "FAULT_INJECT_ENABLED", True)

    def broken(*args):
        raise RuntimeError

    monkeypatch.setattr(event_repo, "update_event_fallback_t3", broken)
    ingest(client, dict(event, simulate_fault="timeout"), 50003)
    ingest(client, event, 40003)


def test_real_decision_timeout(client, monkeypatch):
    import time
    from services import ingest_service
    original = ingest_service.evaluate

    def slow(*args):
        result = original(*args)
        time.sleep(.51)
        return result

    monkeypatch.setattr(config, "DECISION_BUDGET_MS", 500)
    monkeypatch.setattr(ingest_service, "evaluate", slow)
    event = fixture_data("DELAY", "shared")[0]
    result = ingest(client, event)
    assert result["fault_type"] == "timeout" and result["risk_score"] is None
    assert result["decision"] == "pass" and result["degraded"] and not result["case_created"]


def test_disabled_injection_and_same_order_guard(client):
    events = fixture_data("GUARD", "history", 5)
    created = ingest(client, dict(events[2], simulate_fault="timeout"))
    assert created["fault_type"] == "none"
    assert ingest(client, events[3])["decision"] == "pass"
    repeated = dict(events[3], event_no="PAY-GUARD", ip="198.51.100.88")
    assert ingest(client, repeated)["decision"] == "reject"
    with db.read_connection() as conn:
        row = db.query_one(conn, "SELECT status,pay_status,pre_risk_status FROM orders WHERE order_no=%s",
                           (events[2]["order_no"],))
        assert row == dict(status="paid_shipping", pay_status="paid", pre_risk_status=None)


def test_features_and_hot_change(client):
    import json
    events = fixture_data("LIVE", "history", 1)
    event = events[0]
    before = ingest(client, event)
    assert before["decision"] == "pass"
    rule = dict(rule_name="异地登录", rule_code="R-CITY", change_reason="验证异地登录切换", verify_method="simulation",
                event_type="login", score=90, conditions={"groups": [{"logic": "AND", "conditions": [
                    {"feature": "same_user_login_ip_city_diff", "op": "==", "value": True}]}]})
    created = call(client, "POST", "/rules", rule)
    new = dict(event, event_no="LIVE-CITY", ip="10.20.1.2")
    result = ingest(client, new)
    assert result["decision"] == "reject" and result["risk_score"] == 90
    assert ingest(client, event) == dict(before, idempotent_replay=True)
    with db.read_connection() as conn:
        snapshot = db.query_one(conn, "SELECT feature_snapshot FROM risk_event WHERE id=%s", (result["event_id"],))
        assert json.loads(snapshot["feature_snapshot"])["same_user_login_ip_city_diff"] is True
    call(client, "POST", "/rules/" + str(created["rule_id"]) + "/toggle",
         dict(enabled=False, change_reason="关闭异地登录测试", verify_method="simulation"))
    assert ingest(client, dict(new, event_no="live-city"))["decision"] == "pass"


def test_validation_and_missing_subjects(client):
    event = fixture_data("INVALID", "history", 1)[0]
    for key, value in (("event_no", "  "), ("event_time", "not a date"), ("ip", "300.0.0.1"), ("device_id", "lower")):
        ingest(client, dict(event, **{key: value}), 10001)
    ingest(client, dict(event, login_channel="unknown"), 10002)
    ingest(client, dict(event, user_id="MISSING"), 20002)
    pay = dict(event, event_type="order_pay", order_no="UNKNOWN", pay_method="wechat", pay_amount="100.00")
    ingest(client, pay, 20003)
    for value in (0, -1, "0", "0.001", "NaN", "1e3", True):
        ingest(client, dict(pay, pay_amount=value), 10001)


def test_failed_audit_rolls_back_all_changes(client, monkeypatch):
    from repositories import audit_repo
    before = call(client, "GET", "/audit-logs/verify", role="admin")
    monkeypatch.setattr(audit_repo, "update_audit_head", lambda *args: 0)
    rule = dict(rule_code="ROLLBACK", rule_name="回滚验证", event_type="order_pay", score=30,
                conditions=call(client, "GET", "/rules/1")["conditions"],
                change_reason="审计写入故障测试", verify_method="simulation")
    call(client, "POST", "/rules", rule, code=50001)
    call(client, "POST", "/lists/import", code=50001,
         files={"file": ("audit.csv", "grey,device,ROLLBACK,审计回滚,\n".encode())})
    assert call(client, "GET", "/lists?keyword=ROLLBACK")["total"] == 0
    assert call(client, "GET", "/rules?keyword=ROLLBACK")["total"] == 0
    with db.read_connection() as conn:
        assert not db.query_one(conn, "SELECT id FROM rule_version WHERE rule_code=%s", ("ROLLBACK",))
    assert call(client, "GET", "/audit-logs/verify", role="admin") == before


def test_concurrent_writers(client):
    from threading import Barrier

    def race(method, path, body):
        start = Barrier(2)

        def submit():
            start.wait(timeout=5)
            return client.request(method, "/api" + path, json=body,
                                  headers=client.roles["strategist"]).json()["code"]

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            return sorted(f.result() for f in futures)

    data = dict(list_type="grey", dimension="device", value="RACE-LIST", reason="并发去重")
    assert race("POST", "/lists", data) == [0, 20004]
    thresholds = call(client, "GET", "/thresholds")
    change = dict(version=thresholds["version"], review_threshold=60, reject_threshold=80,
                  change_reason="并发修改阈值验证", verify_method="experience")
    assert race("PUT", "/thresholds", change) == [0, 40006]
    assert call(client, "GET", "/audit-logs/verify", role="admin")["valid"]


def test_import_rejects_bad_file_and_all_bad_rows(client):
    for filename, content in (("bad.csv", b"x,y,z"), ("bad.xlsx", b"broken"),
                              ("bad.csv", b"x" * (2 * 1024 * 1024 + 1)),
                              ("bad.csv", b"black,device,X,test,\n" * 1001)):
        call(client, "POST", "/lists/import", code=10001, files={"file": (filename, content)})
    body = ("黑名单,地址,Room A,重复,\n黑名单,地址,room a,重复,\n"
            "grey,user,lower,错误,\nwhite,phone,123,错误,\nblack,ip,10.1.2.3,日期错误,2026-02-29\n")
    result = call(client, "POST", "/lists/import", code=20005, files={"file": ("rows.csv", body.encode())})
    assert [e["row_no"] for e in result["errors"]] == [1, 2, 3, 4, 5]
    assert result["imported_count"] == 0


def test_list_priority_and_archived_evidence(client):
    import json
    event = fixture_data("PRIORITY", "history", 1)[0]
    for color in ("grey", "white", "black"):
        call(client, "POST", "/lists", dict(list_type=color, dimension="device",
                                              value=event["device_id"], reason="验证优先级"))
        result = ingest(client, dict(event, event_no="PRIORITY-" + color))
        assert result["risk_score"] == {"grey": 30, "white": 0, "black": 100}[color]
    with db.read_connection() as conn:
        rows = db.query_all(conn, "SELECT list_basis FROM risk_event WHERE user_id=%s ORDER BY id",
                            (result["buyer_id"],))
        basis = [json.loads(row["list_basis"]) for row in rows]
        assert [b["short_circuit"] for b in basis] == [None, "white", "black"]
        assert all(len(basis[-1][color]) == 1 for color in ("grey", "white", "black"))


def fixture_data(batch, scenario, history=0):
    from datetime import datetime
    from scripts.simulate_events import build_fixture, prepare_buyers
    buyers, events = build_fixture(datetime(2026, 12, 21), batch, scenario, history)
    prepare_buyers(buyers)
    return events


def ingest(client, event, code=0):
    return call(client, "POST", "/events/ingest", event, code=code, role="admin")


def test_scenarios(client):
    import json
    events = fixture_data("SCENE", "all", 10)
    results = [ingest(client, e) for e in events]
    assert all(r["fault_type"] == "none" for r in results)
    coupon = [r for r in results if r["event_type"] == "coupon_receive" and r["device_no"] == "D-SCENE-M01"]
    assert [r["risk_score"] for r in coupon] == [30, 65, 100, 100]
    assert [r["case_created"] for r in coupon] == [False, True, True, True]
    refund = [r for r in results if r["event_type"] == "after_sale_apply" and r["buyer_no"] == "U-SCENE-R4"]
    assert [r["risk_score"] for r in refund] == [70, 70]
    assert refund[0]["case_no"] == refund[1]["case_no"]
    assert refund[0]["case_created"] and not refund[1]["case_created"]
    assert results[-41]["decision"] == "reject"
    assert all(r["decision"] == "review" for r in results[-40:-20])
    assert len({r["case_id"] for r in results[-40:-20]}) == 1
    assert all(r["decision"] == "reject" for r in results[-20:])
    assert len({r["case_id"] for r in results[-20:]}) == 20
    for event in events:
        r = ingest(client, event)
        assert r["idempotent_replay"]
    with db.read_connection() as conn:
        rows = db.query_all(conn, """SELECT feature_snapshot,judge_ms,biz_status FROM risk_event
            WHERE event_no LIKE %s ORDER BY event_time,id""", ("SCENE-%",))
        assert len(rows) == len(events)
        assert all(len(json.loads(r["feature_snapshot"])) == 14 and r["judge_ms"] <= 3000 for r in rows)
        assert json.loads(rows[2]["feature_snapshot"])["same_user_unpaid_order_cnt_24h"] == 1
        assert json.loads(rows[4]["feature_snapshot"])["same_phone_refund_rate_24h"] == 1
        assert db.query_one(conn, "SELECT event_count FROM risk_case WHERE id=%s", (refund[0]["case_id"],))["event_count"] == 2
        assert db.query_one(conn, "SELECT COUNT(*) AS n FROM event_hits WHERE event_id=%s", (coupon[-1]["event_id"],))["n"] == 3


def test_list_lifecycle(client):
    data = dict(list_type="black", dimension="phone", value="13811112222", reason="测试")
    item = call(client, "POST", "/lists", data)["list_entry"]
    assert item["expire_at"] is None
    path = "/lists/" + str(item["id"])
    call(client, "POST", "/lists", data, 20004)
    assert call(client, "PUT", path, {"reason": "修改原因"})["reason"] == "修改原因"
    assert call(client, "POST", path + "/remove", {"remove_reason": "误加"})["effective_status"] == "removed"
    call(client, "PUT", path, {"reason": "过期测试"}, 30009)
    assert call(client, "POST", "/lists", data)["reactivated"]
    assert call(client, "GET", "/lists?keyword=13811112222&effective_status=active")["total"] == 1
    assert call(client, "POST", "/lists", dict(data, list_type="grey"))["list_entry"]["expire_at"].endswith("23:59:59")
    assert call(client, "GET", "/audit-logs/verify", role="admin")["valid"]


def test_import(client):
    from io import BytesIO
    from openpyxl import Workbook

    template = client.get("/api/lists/import-template", headers=client.roles["strategist"]).content
    assert template.startswith(b"\xef\xbb\xbf")
    body = template + "black,device,DEV-BLK-002,重复,\nblack,device,DEV-BLK-001,已存在,\n".encode()
    result = call(client, "POST", "/lists/import", code=20005, files={"file": ("bad.csv", body)})
    assert [r["row_no"] for r in result["errors"]] == [2, 3, 4]
    assert call(client, "GET", "/lists?keyword=DEV-BLK-002")["total"] == 0
    assert call(client, "POST", "/lists/import", files={"file": ("ok.csv", template)})["inserted_count"] == 1
    book, buffer = Workbook(), BytesIO()
    book.active.append(["名单类型", "维度", "值", "原因", "到期日"])
    book.active.append(["灰名单", "IP", "203.0.113.55", "重激活", None])
    book.save(buffer)
    assert call(client, "POST", "/lists/import", files={"file": ("ok.xlsx", buffer.getvalue())})["reactivated_count"] == 1
    assert call(client, "GET", "/audit-logs/verify", role="admin")["valid"]
