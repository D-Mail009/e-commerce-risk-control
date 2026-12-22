"""PRD V1.6 跨模块功能验收。所有数据只在本模块独享的临时实例中生成。"""
from datetime import datetime, timedelta

import pytest

from core import database as db
from core.response import BJ_TZ
from domain.enums import EVENT_TYPES
from scripts.simulate_events import build_fixture, prepare_buyers

STRATEGIST = "strategist_a"
SECOND = "reviewer_b"
META = dict(change_reason="验收规则变更验证", verify_method="replay")


def fixture(batch, scenario="history", history=0):
    buyers, events = build_fixture(datetime.now(BJ_TZ), batch, scenario, history)
    prepare_buyers(buyers)
    for event in events:
        if scenario == "history":
            event["event_time"] = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")
    return events


def test_event_documents_and_samples(api, monkeypatch):
    from repositories import event_repo
    events = fixture("ACTYPES", history=5)
    invalid = dict(events[2], event_no="NO-AMOUNT")
    del invalid["amount"]
    before = api("dashboard/overview")["metrics"]["event_count"]
    api("events/ingest", invalid, code=10001)
    results = [api("events/ingest", e) for e in events]
    assert all(r["decision"] == "pass" for r in results)
    board = api("dashboard/overview")
    assert board["metrics"]["event_count"] == before + 5
    assert {r["event_type"] for r in board["recent_events"] if r["event_no"].startswith("ACTYPES")} == set(EVENT_TYPES)
    with db.read_connection() as conn:
        for table in ("orders", "coupon_records", "after_sales"):
            assert db.query_one(conn, "SELECT COUNT(*) AS n FROM " + table + " WHERE buyer_id=%s",
                                (results[0]["buyer_id"],))["n"] == 1
    sample = api("simulate/samples?keyword=ACTYPES&event_type=coupon_receive")["list"][0]
    f = sample["features"]
    assert len(f) == 14 and f["same_device_coupon_cnt_1h"] == 1 and f["same_device_reg_users_24h"] == 1
    assert f["user_reg_age_hours"] >= 24 and f["same_device_order_cnt_1h"] == 0
    def forbidden(*args):
        pytest.fail("仿真不应再次读取样本或重算窗口")
    for name in ("collect_features", "list_sample_events", "find_event_by_no"):
        monkeypatch.setattr(event_repo, name, forbidden)
    manual = dict(event_type="coupon_receive", features=f)
    outputs = [api("simulate", p) for p in (manual, manual, sample, sample)]
    for result in outputs:
        assert result["input"]["features"] == f
        for key in ("score", "decision", "rule_hits", "risk_level", "list_check"):
            assert result[key] == outputs[0][key]
    assert api("dashboard/overview")["metrics"] == board["metrics"]


def test_expiry_and_atomic_import(api):
    def lists(query):
        return api("lists?" + query, role=STRATEGIST)
    assert lists("keyword=203.0.113.55&effective_status=expired")["total"] == 1
    event = fixture("ACEXPIRE", history=1)[0]
    assert api("events/ingest", dict(event, ip="203.0.113.55"))["risk_score"] == 0
    assert lists("keyword=203.0.113.55&effective_status=expired")["total"] == 1
    for color in ("white", "black", "grey"):
        entry = dict(list_type=color, dimension="device", value="AC-" + color.upper(), reason="有效期核对")
        row = api("lists", entry, role=STRATEGIST)["list_entry"]
        if color == "grey":
            expected = (datetime.now(BJ_TZ).date()+timedelta(days=30)).isoformat()
            assert row["expire_at"] == expected + " 23:59:59"
        else:
            assert row["expire_at"] is None
    csv = [f"black,device,ACIMPORT-{i},验收测试," for i in range(5)]
    csv[2] = "black,phone,123,手机非法,"
    errors = api("lists/import", role=STRATEGIST, code=20005,
                 files={"file": ("five.csv", "\n".join(csv).encode())})
    assert [e["row_no"] for e in errors["errors"]] == [3]
    assert lists("keyword=ACIMPORT")["total"] == 0


def test_estimate_by_decision(api):
    def amount():
        return float(api("dashboard/overview")["metrics"]["estimated_recovered_amount"])
    baseline = amount()
    login, coupon, order = fixture("ACMONEY", history=3)
    for event, delta in [(login, 0), (coupon, 150), (order, 350)]:
        result = api("events/ingest", dict(event, ip="198.51.100.88"))
        assert result["decision"] == "reject" and amount() == baseline + delta
    path = "cases/" + result["case_no"]
    api(path+"/reopen", dict(round_no=1, reason="订单复查"))
    api(path+"/claim", dict(round_no=2), role=SECOND)
    api(path+"/reverse", dict(round_no=2, conclusion="manual_pass", reason="核实正常"), role=SECOND)
    assert amount() == baseline + 150
    refund = [api("events/ingest", e) for e in fixture("ACREFUND", "refund")]
    assert amount() == baseline + 150 and refund[-1]["case_no"] == refund[-2]["case_no"]
    path = "cases/" + refund[-1]["case_no"]
    api(path+"/claim", dict(round_no=1))
    api(path+"/dispose", dict(round_no=1, conclusion="manual_reject", reason="核实违规"))
    assert amount() == baseline + 4450


def test_invalid_policy(api):
    before = api("thresholds", role=STRATEGIST)
    for review, reject in ((80, 70), (0, 70), (60, 100)):
        api("thresholds", dict(META, version=before["version"], review_threshold=review, reject_threshold=reject),
            10003, STRATEGIST, "PUT")
    assert before == api("thresholds", role=STRATEGIST)
    rule = api("rules/1", role=STRATEGIST)
    body = {key: rule[key] for key in ("rule_name", "score", "event_type", "conditions", "version")}
    for missing in META:
        invalid = dict(body, **META)
        del invalid[missing]
        api("rules/1", invalid, 10001, STRATEGIST, "PUT")
    clause = dict(feature="user_reg_age_hours", op="<", value=12)
    group = dict(logic="AND", conditions=[clause])
    for conditions in ([group], [clause]*11, [dict(clause, feature="missing")], [dict(clause, value=True)]):
        invalid = dict(groups=[dict(logic="AND", conditions=conditions)])
        api("rules/1", dict(body, **META, conditions=invalid), 10003, STRATEGIST, "PUT")
    assert api("rules/1", role=STRATEGIST) == rule


def test_hot_update_preserves_evidence(api):
    events = fixture("ACVERSION", "coupon")
    results = [api("events/ingest", e) for e in events[:3]]
    paths = ["cases/" + r["case_no"] for r in results[1:]]
    api(paths[0]+"/claim", dict(round_no=1))
    frozen = [api(path)["events"][0] for path in paths]
    rule = api("rules/3", role=STRATEGIST)
    body = {k: rule[k] for k in ("rule_name", "event_type", "conditions", "version")}
    api("rules/3", dict(body, score=25, **META), role=STRATEGIST, method="PUT")
    assert api("events/ingest", events[3])["risk_score"] == 90
    api(paths[1]+"/reopen", dict(round_no=1, reason="规则改版复核"))
    for path, old in zip(paths, frozen):
        current = api(path, role=SECOND)["events"][0]
        assert current["version_diff_warning"]
        for field in ("feature_snapshot", "hit_rules", "rule_snapshot", "risk_score", "decision"):
            assert current[field] == old[field]
    api("rules/3", dict(body, score=rule["score"], **META) | {"version": rule["version"]+1},
        role=STRATEGIST, method="PUT")
