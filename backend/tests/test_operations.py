"""从全新临时实例的真实接口操作生成独立运营核对资料，导出只在显式指定时执行。"""
import json
import os
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from core import database as db
from core.response import BJ_TZ, to_bj_str
from domain.enums import AUDIT_ACTION_TYPES
from scripts.simulate_events import build_fixture, prepare_buyers


def test_operations(api):
    today = datetime.now(BJ_TZ)
    buyers, events = build_fixture(today, "OPS", "coupon")
    prepare_buyers(buyers)
    queue = [api("events/ingest", e) for e in events]
    expected = []

    def act(action, path, body=None, **params):
        rid = f"ops-{len(expected):04d}-{action}"
        result = api(path, body, request_id=rid, **params)
        expected.append(dict(request_id=rid, action_type=action))
        if action == "reverse":
            expected.append(dict(request_id=rid, action_type="biz_recover"))
        return result

    path = "cases/" + queue[1]["case_no"]
    api(path+"/claim", dict(round_no=1))
    act("manual_dispose", path+"/dispose", dict(round_no=1, conclusion="manual_pass", reason="核验正常交易"))
    act("archive", path+"/archive", dict(round_no=1))
    buyers, events = build_fixture(today, "OPSSHARED", "shared")
    prepare_buyers(buyers)
    path = "cases/" + api("events/ingest", events[0])["case_no"]
    act("reopen", path+"/reopen", dict(round_no=1, reason="共享网络复核"))
    api(path+"/claim", dict(round_no=2), role="reviewer_b")
    reverse = act("reverse", path+"/reverse", dict(round_no=2, conclusion="manual_pass", reason="共享网络正常"),
                  role="reviewer_b")
    assert reverse["recovery_batch"]["overall_result"] == "success"
    confirm = api(path)["pending_blacklist_confirm"]
    act("blacklist_remove", path+"/blacklist-confirm", dict(confirm_batch_id=confirm["confirm_batch_id"],
        items=[dict(list_entry_id=row["list_entry_id"], decision="remove") for row in confirm["items"]]),
        role="reviewer_b")
    role = "strategist_a"
    meta = dict(change_reason="隔离核验策略变更", verify_method="simulation", version=1)
    rule = api("rules/1", role=role)
    act("rule_change", "rules/1", dict(meta, rule_name=rule["rule_name"], conditions=rule["conditions"],
        event_type="all", score=32), role=role, method="PUT")
    act("threshold_change", "thresholds", dict(meta, review_threshold=60, reject_threshold=85),
        role=role, method="PUT")
    act("list_import", "lists/import", role=role, files={"file": ("ops.csv", "grey,device,DEV-OPS,核对演示,".encode())})
    admin = "admin_a"
    assert api("audit-logs/verify", role=admin)["valid"]
    audits = []
    for action in AUDIT_ACTION_TYPES:
        page = api("audit-logs?action_type="+action, role=admin)
        assert page["total"] == 1
        row = api("audit-logs/"+str(page["list"][0]["audit_id"]), role=admin)
        assert row["username"] and row["created_at"] and row["action_type"] == action
        item = dict(action_type=action, request_id=row["request_id"], chain_seq=row["chain_seq"])
        if action == "rule_change":
            item.update(before=row["before_json"], after=row["after_json"])
            assert item["before"]["score"] == 30 and item["after"]["score"] == 32
        if action == "archive":
            assert row["before_json"]["status"] == "resolved" and row["after_json"]["status"] == "archived"
        audits.append(item)
    assert Counter((a["request_id"], a["action_type"]) for a in audits) == Counter(
        (e["request_id"], e["action_type"]) for e in expected)
    with db.read_connection() as conn:
        cases = db.query_all(conn, "SELECT case_no,source,created_at,status FROM risk_case ORDER BY id")
    for case in cases:
        case["created_at"] = to_bj_str(case["created_at"])
    assert [c["status"] for c in cases if c["source"] == "system_review"] == ["archived"]
    if os.getenv("EXPORT_OPERATIONS"):
        data = dict(week_start=str(today.date()-timedelta(days=today.weekday())), cases=cases, expected=expected,
                    audits=audits)
        with Path(os.environ["EXPORT_OPERATIONS"]).open("x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
