import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from core import config, database as db
from isolated_mysql import isolated_mysql
from main import create_app
from scripts.simulate_events import build_fixture, prepare_buyers

pytestmark = pytest.mark.skipif(os.getenv("TEST_MYSQL") != "1", reason="未启用独立 MySQL 集成测试")


@pytest.fixture(scope="module")
def api():
    with isolated_mysql() as settings, pytest.MonkeyPatch.context() as patch:
        for key, value in settings.items():
            patch.setattr(config, key, value)
        patch.setattr(config, "FAULT_INJECT_ENABLED", True)
        with TestClient(create_app()) as http:
            headers = {}
            for role in ("reviewer_a", "reviewer_b", "strategist_a", "admin_a"):
                token = http.post("/api/auth/login", json=dict(username=role, password="123456")).json()["data"]["token"]
                headers[role] = {"Authorization": "Bearer " + token}

            def request(path, body=None, code=0, role="reviewer_a", method=None):
                resp = http.request(method or ("POST" if body is not None else "GET"), "/api/" + path,
                                    headers=headers[role], json=body)
                result = resp.json()
                if code is None:
                    return result["code"]
                assert result["code"] == code, (path, result)
                return result["data"]

            yield request


def sample(api, batch, scenario="coupon", fixture=None):
    buyers, events = build_fixture(datetime(2026, 12, 21), batch, scenario, fixture=fixture)
    prepare_buyers(buyers)
    return [api("events/ingest", e, role="admin_a") for e in events]


def test_queue_and_evidence(api):
    events = sample(api, "READ", "refund")
    path = "cases/" + events[-1]["case_no"]
    api("cases", role="admin_a", code=30201)
    api(path, role="strategist_a", code=30201)
    api("cases/ABSENT", code=30001)
    api("cases?status=invalid", code=10002)
    api("cases?trigger_time_start=wrong", code=10001)
    rows = api("cases?keyword=U-READ-R4&quick_view=pending&status=archived")
    assert rows["total"] == rows["counts"]["pending_review"] == 1
    data = api(path)
    assert not data["case"]["claimed_by"] and not data["actions"]
    assert len(data["events"]) == 2
    assert data["events"][0]["biz_doc"]["amount"] == "2500.00"
    assert data["events"][1]["biz_doc"]["amount"] == "1800.00"
    assert data["events"][1]["biz_doc"]["order_no"]
    assert len(data["events"][0]["hit_rules"]) == 2
    assert data["summary"]["original_risk_score"] == 70
    assert not data["events"][0]["version_diff_warning"]
    assert data["user_profile"]["phone_masked"][3:7] == "****"
    assert api(path + "/audit-trail")["total"] == 0


def test_graph_limit_and_fallback(api):
    buyers, events = build_fixture(datetime(2026, 12, 21), "GRAPH", "history", fixture="demo")
    prepare_buyers(buyers)
    for e in events:
        if e["event_type"] == "order_create":
            api("events/ingest", e)
            order = e
    result = api("events/ingest", {k: order[k] for k in ("user_id", "device_id", "ip", "order_no", "event_time")}
                 | dict(event_no="GRAPH-PAY", event_type="order_pay", pay_method="wechat", pay_amount="200.00",
                        simulate_fault="exception"))
    detail = api("cases/" + result["case_no"])
    item, graph = detail["events"][0], detail["graph"]
    assert item["rule_snapshot"] == [] and not item["version_diff_warning"] and item["feature_snapshot"] is None
    assert graph["truncated"] and graph["total_nodes"] == 27 and len(graph["nodes"]) == 20
    nodes = {n["node_id"] for n in graph["nodes"]}
    assert graph["center"]["node_id"] in nodes
    assert nodes == {e[k] for e in graph["edges"] for k in ("source", "target")}
    assert next(n for n in graph["nodes"] if n["node_id"] == "buyer:U-GRAPH-G4")["event_count"] == 4
    assert {e["relation_type"] for e in graph["edges"]} == {"same_device", "same_phone", "same_address", "same_ip"}


def test_exclusive_claim(api):
    path = "cases/" + sample(api, "LOCK")[1]["case_no"]
    body = dict(round_no=1)
    api(path + "/claim", dict(round_no=2), 40001)
    def claim(role):
        return api(path + "/claim", body, code=None, role=role)
    roles = ["reviewer_a", "reviewer_b"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(claim, roles))
    assert sorted(results) == [0, 40002]
    loser = roles[results.index(40002)]
    winner = next(r for r in roles if r != loser)
    api(path + "/claim", body, 30002, winner)
    api(path + "/release", body, 40002, loser)
    assert api("cases?quick_view=my_reviewing&keyword=U-LOCK", role=winner)["total"] == 1
    assert api(path + "/release", body, role=winner)["status"] == "pending_review"
    assert not api(path)["actions"]


PASS = dict(round_no=1, conclusion="manual_pass", reason="核实正常")
REVERSE = dict(PASS, round_no=2)
SECOND = "reviewer_b"


def opened(api, number):
    path = "cases/" + number
    api(path + "/reopen", dict(round_no=1, reason="申请复查"))
    api(path + "/claim", dict(round_no=2), 30008)
    api(path + "/claim", dict(round_no=2), role=SECOND)
    return path


def test_manual_disposal_and_archive(api):
    path = "cases/" + sample(api, "RELEASE", "refund")[-1]["case_no"]
    api(path + "/dispose", PASS, 30002)
    api(path + "/claim", dict(round_no=1))
    api(path + "/dispose", PASS, 40002, SECOND)
    result = api(path + "/dispose", PASS)
    assert [i["result"] for i in result["biz_restore"]] == ["recovered"] * 2
    assert api(path + "/dispose", dict(PASS, reason="重试放行")) == dict(result, idempotent_replay=True)
    api(path + "/dispose", dict(PASS, conclusion="manual_reject"), 40004)
    data = api(path)
    assert all(e["current_decision"] == "pass" and e["decision"] == "review"
               and e["biz_doc"]["status"] == "pending_process" for e in data["events"])
    assert data["recovery_batch"] is None
    api(path + "/reopen", dict(round_no=1, reason="再次审核"), 30003)
    archived = api(path + "/archive", dict(round_no=1))
    assert api(path + "/archive", dict(round_no=1)) == dict(archived, idempotent_replay=True)
    api(path + "/archive", dict(round_no=1), 30007, SECOND)
    api(path + "/claim", dict(round_no=1), 30007)
    assert api(path)["case"]["status"] == "archived"
    assert api("cases?keyword=" + archived["case_no"])["total"] == 0
    assert api("cases?quick_view=all&keyword=" + archived["case_no"])["counts"]["archived"] == 1
    assert [a["action_type"] for a in api(path + "/audit-trail")["list"]] == ["manual_dispose", "archive"]


def test_exact_targets_and_rollback(api, monkeypatch):
    from services import audit_service
    path = "cases/" + sample(api, "TARGET")[1]["case_no"]
    api(path + "/claim", dict(round_no=1))
    target = dict(dimension="user", value="U-TARGET-2")
    device = dict(dimension="device", value="D-TARGET-M01")
    payload = dict(PASS, conclusion="manual_reject_blacklist", blacklist_targets=[target, device, device])
    api(path + "/dispose", dict(payload, blacklist_targets=[dict(target, value="OUTSIDE")]), 10001)
    with monkeypatch.context() as m:
        def fail(*args):
            from core.exceptions import BizError
            raise BizError(50001)
        m.setattr(audit_service, "append_audit", fail)
        api(path + "/dispose", payload, 50001)
    assert api(path)["events"][0]["biz_doc"]["status"] == "suspended"
    assert api("lists?keyword=TARGET", role="strategist_a")["total"] == 0
    result = api(path + "/dispose", payload)
    assert len(result["blacklist"]["added"]) == 2
    assert api(path + "/dispose", dict(payload, blacklist_targets=[device, target]))["idempotent_replay"]
    api(path + "/dispose", dict(payload, blacklist_targets=[device]), 40004)
    assert api(path)["events"][0]["biz_doc"]["status"] == "invalid_by_risk"


def test_reversal_keep_and_multiple_rounds(api):
    path = opened(api, sample(api, "REOPEN", "shared")[0]["case_no"])
    reject = dict(REVERSE, conclusion="manual_reject")
    api(path + "/reverse", REVERSE, 30008)
    assert not api(path + "/reverse", reject, role=SECOND)["recovery_batch"]
    assert api(path + "/reverse", reject, role=SECOND)["idempotent_replay"]
    api(path + "/reverse", REVERSE, 40004, SECOND)
    api(path + "/reopen", dict(round_no=2, reason="补充材料"))
    api(path + "/claim", dict(round_no=3), role=SECOND)
    payload = dict(REVERSE, round_no=3)
    result = api(path + "/reverse", payload, role=SECOND)
    assert result["original_conclusion"] == "auto_reject"
    assert result["recovery_batch"]["overall_result"] == "success"
    assert api(path + "/reverse", payload, role=SECOND) == dict(result, idempotent_replay=True)
    api(path + "/archive", dict(round_no=3), 30005)
    confirm = api(path)["pending_blacklist_confirm"]
    assert confirm["items"][0]["value"] == "198.51.100.88"
    keep = dict(confirm_batch_id=confirm["confirm_batch_id"],
                items=[dict(list_entry_id=confirm["items"][0]["list_entry_id"], decision="keep")])
    api(path + "/blacklist-confirm", dict(keep, items=keep["items"] * 2), 10001)
    assert api(path + "/blacklist-confirm", keep)["removed"] == []
    api(path + "/blacklist-confirm", keep, 30004)
    api(path + "/reopen", dict(round_no=3, reason="重复重开"), 30003)
    api(path + "/archive", dict(round_no=3))
    trail = api(path + "/audit-trail")["list"]
    assert [i["action_type"] for i in trail] == ["reopen", "reverse", "reopen", "reverse", "biz_recover", "archive"]
    assert api(path)["recovery_batch"]["items"][0]["result"] == "recovered"


def test_interrupted_recovery(api, monkeypatch):
    from repositories import case_repo
    from core.exceptions import BizError
    path = opened(api, sample(api, "RESUME")[-1]["case_no"])
    with monkeypatch.context() as m:
        def interrupt(*args):
            raise BizError(50002)
        m.setattr(case_repo, "finish_recovery", interrupt)
        api(path + "/reverse", REVERSE, 50002, SECOND)
    batch = api(path)["recovery_batch"]
    assert batch["status"] == "in_progress" and batch["items"][0]["result"] == "recovered"
    api(path + "/archive", dict(round_no=2), 30006)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: api(path + "/reverse", REVERSE, role=SECOND), range(2)))
    assert all(r["idempotent_replay"] and r["recovery_batch"]["recovered_count"] == 1 for r in results)
    assert api(path + "/audit-trail")["total"] == 3


def test_blacklist_confirmation_atomic(api):
    entries = []
    for dim, val in (("device", "D-CHECK-M01"), ("user", "U-CHECK-1")):
        entry = api("lists", dict(list_type="black", dimension=dim, value=val, reason="复核测试"),
                    role="strategist_a")["list_entry"]
        entries.append(entry)
    path = opened(api, sample(api, "CHECK")[0]["case_no"])
    confirm = api(path + "/reverse", REVERSE, role=SECOND)["blacklist_confirm"]
    assert len(confirm["items"]) == 2
    items = [dict(list_entry_id=e["list_entry_id"], decision="remove") for e in confirm["items"]]
    body = dict(confirm_batch_id=confirm["confirm_batch_id"], items=items)
    api("lists/" + str(items[1]["list_entry_id"]) + "/remove", dict(remove_reason="已确认移出"), role="strategist_a")
    api(path + "/blacklist-confirm", body, 40005)
    assert api(path)["pending_blacklist_confirm"] == confirm
    items[1]["decision"] = "keep"
    assert len(api(path + "/blacklist-confirm", body)["removed"]) == 1
    assert not api(path)["pending_blacklist_confirm"]
    assert api("audit-logs/verify", role="admin_a")["valid"]


def test_expired_coupon_is_failed_and_audited(api):
    buyers, events = build_fixture(datetime(2026, 12, 21), "PAST", "history", fixture="demo")
    prepare_buyers(buyers)
    expired = next(e for e in events if e["event_type"] == "coupon_receive")
    path = opened(api, api("events/ingest", expired)["case_no"])
    result = api(path + "/reverse", REVERSE, role=SECOND)
    batch = result["recovery_batch"]
    assert batch["status"] == "failed" and batch["failed_count"] == 1
    assert batch["items"][0]["reason"] == "券已过期"
    assert api(path)["case"]["status"] == "resolved"
    assert api(path + "/audit-trail")["list"][-1]["action_type"] == "biz_recover"


@pytest.mark.parametrize("state,outcome", [("cancelled_by_user", "not_required"),
                                            ("closed_timeout", "failed"), ("cancelled_by_risk", "recovered")])
def test_order_reversal(api, state, outcome):
    batch = {"cancelled_by_user": "CANCEL", "closed_timeout": "CLOSED", "cancelled_by_risk": "RESTORE"}[state]
    buyers, events = build_fixture(datetime(2026, 12, 21), batch, "history", history=3)
    prepare_buyers(buyers)
    order = dict(events[-1], ip="198.51.100.88")
    path = opened(api, api("events/ingest", order)["case_no"])
    if state != "cancelled_by_risk":
        # 只在临时 MySQL 内模拟外部商城对本测试新订单的状态变更。
        with db.write_transaction() as conn:
            assert db.execute(conn, "UPDATE orders SET status=%s WHERE order_no=%s AND status='cancelled_by_risk'",
                              (state, order["order_no"])) == 1
    result = api(path + "/reverse", REVERSE, role=SECOND)
    assert result["recovery_batch"]["items"][0]["result"] == outcome
    assert result["recovery_batch"]["overall_result"] == ("failed" if outcome == "failed" else "success")
    assert api(path)["events"][0]["biz_doc"]["status"] == ("created" if outcome == "recovered" else state)


def test_other_order_hold_and_manual_reject(api):
    buyers, events = build_fixture(datetime(2026, 12, 21), "HOLDS", "history", history=4)
    prepare_buyers(buyers)
    first = api("events/ingest", dict(events[2], ip="198.51.100.88"))
    pay = api("events/ingest", dict(events[3], simulate_fault="timeout"))
    path = "cases/" + pay["case_no"]
    api(path + "/claim", dict(round_no=1))
    result = api(path + "/dispose", PASS)
    assert result["biz_restore"][0]["result"] == "not_required"
    assert api("cases/" + first["case_no"])["events"][0]["biz_doc"]["status"] == "cancelled_by_risk"

    buyers, events = build_fixture(datetime(2026, 12, 21), "BLOCK", "history", history=4)
    prepare_buyers(buyers)
    api("events/ingest", events[2])
    pay = api("events/ingest", dict(events[3], simulate_fault="exception"))
    path = "cases/" + pay["case_no"]
    api(path + "/claim", dict(round_no=1))
    api(path + "/dispose", dict(PASS, conclusion="manual_reject"))
    assert api(path)["events"][0]["biz_doc"]["status"] == "cancelled_by_risk"


def test_reversed_login_written_once(api):
    buyers, events = build_fixture(datetime(2026, 12, 21), "LOG", "history", history=1)
    prepare_buyers(buyers)
    login = api("events/ingest", dict(events[0], ip="198.51.100.88"))
    path = opened(api, login["case_no"])
    for _ in range(2):
        data = api(path + "/reverse", REVERSE, role=SECOND)
        assert data["recovery_batch"]["recovered_count"] == 1
    with db.read_connection() as conn:
        assert db.query_one(conn, "SELECT COUNT(*) AS n FROM login_history WHERE source_event_id=%s",
                            (login["event_id"],))["n"] == 1


def test_merged_snapshots_are_event_specific(api):
    buyers, events = build_fixture(datetime(2026, 12, 21), "FROZEN", "review20")
    prepare_buyers(buyers)
    path = "cases/" + api("events/ingest", events[0])["case_no"]
    rule = api("rules/2", role="strategist_a")
    meta = dict(change_reason="校验每笔历史快照", verify_method="experience")
    def update_rule(version, score):
        return api("rules/2", dict(meta, version=version, rule_name=rule["rule_name"], score=score,
                                  conditions=rule["conditions"], event_type=rule["event_type"]),
                   role="strategist_a", method="PUT")
    changed = update_rule(rule["version"], 36)
    try:
        api("events/ingest", events[1])
        detail = api(path)
        assert [e["risk_score"] for e in detail["events"]] == [65, 66]
        assert [e["version_diff_warning"] for e in detail["events"]] == [True, False]
        assert [next(r["score"] for r in e["rule_snapshot"] if r["rule_id"] == 2)
                for e in detail["events"]] == [35, 36]
        assert detail["summary"]["original_risk_score"] == 65
    finally:
        update_rule(changed["version"], rule["score"])


@pytest.mark.parametrize("endpoint", ["", "/1", "/1/audit-trail", "/1/claim", "/1/release", "/1/dispose",
                                      "/1/reopen", "/1/reverse", "/1/blacklist-confirm", "/1/archive"])
def test_reviewer_only(api, endpoint):
    body = None if endpoint in ("", "/1", "/1/audit-trail") else {}
    for role in ("admin_a", "strategist_a"):
        api("cases" + endpoint, body, 30201, role)


@pytest.mark.parametrize("committed", [False, True])
def test_reconcile_recovery_timeout(api, monkeypatch, committed):
    from contextlib import contextmanager
    from services import case_service
    path = opened(api, sample(api, "RECEIPT" if committed else "DELAY")[-1]["case_no"])
    original = case_service.transaction
    calls = 0

    @contextmanager
    def timeout_once():
        nonlocal calls
        calls += 1
        with original() as conn:
            yield conn
            if calls == 1 and not committed:
                raise TimeoutError
        if calls == 1:
            raise TimeoutError

    monkeypatch.setattr(case_service, "transaction", timeout_once)
    response = api(path + "/reverse", REVERSE, role=SECOND)
    item = response["recovery_batch"]["items"][0]
    assert item["result"] == ("recovered" if committed else "failed")
    assert api(path)["events"][0]["biz_doc"]["status"] == ("valid" if committed else "invalid_by_risk")
    assert api(path + "/audit-trail")["total"] == 3
