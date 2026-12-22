from datetime import datetime, timedelta

import pytest

from core import database as db
from core.response import BJ_TZ
from domain.ast_validator import FEATURE_DEFAULTS
from scripts.simulate_events import build_fixture, prepare_buyers
from services.dashboard_service import _window


def test_beijing_day_boundaries():
    now = datetime(2026, 1, 1, 0, 0, tzinfo=BJ_TZ)
    for name, days in [("today", 1), ("7d", 7), ("30d", 30)]:
        start, end = _window(name, now)
        assert end == datetime(2026, 1, 1, 15, 59, 59, 999000)
        assert end - start == timedelta(days=days, milliseconds=-1)


def test_read_only_accounts_and_parameters(api):
    for path in ("system/accounts", "system/params"):
        for role in ("strategist_a", "reviewer_a"):
            api(path, code=30201, role=role)
    page = api("system/accounts?page_size=2&page=2", role="admin_a")
    assert page["total"] == 4 and [r["user_id"] for r in page["list"]] == [3, 4]
    assert set(page["list"][0]) == {"user_id", "username", "display_name", "role", "status", "created_at"}
    params = api("system/params", role="admin_a")
    assert len(params) == 7 and params["fallback_policy"]["fail_closed_events"] == ["order_pay", "after_sale_apply"]
    assert params["response_time_budget_ms"] == 3000 and params["audit_retention_days"] == 1095


def test_simulation_isolated(api):
    def counts():
        with db.read_connection() as conn:
            return [db.query_one(conn, "SELECT COUNT(*) AS n FROM " + table)["n"] for table in
                    ("risk_event", "risk_case", "event_hits", "audit_log", "login_history", "coupon_records",
                     "orders", "after_sales", "buyers", "devices", "list_entry")]

    before = counts()
    f = dict(FEATURE_DEFAULTS, is_proxy_or_idc_ip=True, same_device_reg_users_24h=3, same_device_coupon_cnt_1h=3)
    payload = dict(event_type="coupon_receive", features=f, thresholds={"review": 1}, rules=[])
    api("simulate", payload, 30201, "admin_a")
    api("simulate/samples", code=30201, role="admin_a")
    result = api("simulate", payload)
    assert result == api("simulate", payload, role="strategist_a")
    assert result["input"]["rule_set"]["effective_rule_version_ids"] == [2, 3, 1]
    assert result["score"]["capped_score"] == 100 and len(result["rule_hits"]) == 3
    assert result["side_effect"] == "none"
    black = api("simulate", dict(payload, event_basic={"ip": "198.51.100.88"}))
    assert black["list_check"]["short_circuit"] == "black" and not black["rule_hits"]
    for kind in ("login", "coupon_receive", "order_create", "order_pay", "after_sale_apply"):
        for fault in ("timeout", "exception"):
            r = api("simulate", dict(payload, event_type=kind, simulate_fault=fault))
            assert r["decision"]["degraded"] == (kind in ("login", "coupon_receive", "order_create"))
            assert r["decision"]["decision"] == ("pass" if r["decision"]["degraded"] else "review")
            assert r["score"]["raw_score"] == 0 and r["rule_hits"] == []
    for bad in ({}, dict(f, extra=False), dict(f, is_proxy_or_idc_ip=1), dict(f, user_reg_age_hours=True)):
        api("simulate", dict(payload, features=bad), 10001)
    api("simulate", dict(payload, event_type="noop"), 10002)
    api("simulate", dict(payload, simulate_fault="noop"), 10002)
    assert counts() == before


def test_overview_and_reversal(api):
    path = "dashboard/overview"
    before = api(path)["metrics"]
    buyers, events = build_fixture(datetime.now(BJ_TZ), "METRIC", "coupon")
    prepare_buyers(buyers)
    data = [api("events/ingest", e) for e in events]
    overview = api(path, role="strategist_a")
    assert overview["metrics"]["event_count"] == before["event_count"] + 4
    assert overview["metrics"]["pending_case_count"] == before["pending_case_count"] + 1
    assert overview["metrics"]["auto_reject_count"] == before["auto_reject_count"] + 2
    assert float(overview["metrics"]["estimated_recovered_amount"]) == float(before["estimated_recovered_amount"]) + 300
    assert all(0 <= r["reject_share"] <= 100 for r in overview["rule_top10"])
    for name, n in (("today", 24), ("7d", 7), ("30d", 30)):
        result = api(path + "?time_range=" + name, role="admin_a")
        buckets = result["trend"]["buckets"]
        assert len(buckets) == n
        assert sum(b["event_count"] for b in buckets) == sum(result["risk_level_distribution"].values())
        assert result["metrics"]["event_count"] == sum(b["event_count"] for b in buckets)
    case = "cases/" + data[-1]["case_no"]
    api(case + "/reopen", dict(round_no=1, reason="复核核对"))
    assert float(api(path)["metrics"]["estimated_recovered_amount"]) == float(before["estimated_recovered_amount"]) + 150
    api(case + "/claim", dict(round_no=2), role="reviewer_b")
    api(case + "/reverse", dict(round_no=2, reason="确认正常", conclusion="manual_pass"), role="reviewer_b")
    assert api(path)["metrics"]["intercept_rate"] == overview["metrics"]["intercept_rate"]
    samples = api("simulate/samples?keyword=U-METRIC&event_type=coupon_receive&page_size=1")
    assert samples["total"] == 4
    sample = samples["list"][0]
    assert sample["sample_event_no"] == events[-1]["event_no"]
    assert api("simulate", sample)["score"]["capped_score"] == 100


def test_real_degrade_and_filters(api):
    buyers, events = build_fixture(datetime.now(BJ_TZ), "MONITOR", "fault", fault="timeout")
    prepare_buyers(buyers)
    for e in events:
        api("events/ingest", e)
    assert api("simulate/samples?keyword=MONITOR")["total"] == 1
    path = "dashboard/degrade?"
    rows = api(path + "sort_order=asc&fault_type=timeout")
    assert rows["degrade_pass_count"] == 1 and rows["total"] == 2
    assert rows["list"][0]["degraded"] and not rows["list"][0]["case_no"]
    closed = api(path + "event_type=order_pay&fallback_action=fail_closed")
    assert closed["degrade_pass_count"] == closed["total"] == 1 and closed["list"][0]["case_no"]
    assert api(path + "event_no=MONITOR")["total"] == 0
    for param in ("time_range=9d", "fault_type=bad", "event_type=no", "sort_order=invalid", "fallback_action=x"):
        api(path + param, code=10002)
    api(path + "page_size=101", code=10001)
    api("dashboard/overview?time_range=bad", code=10002)
