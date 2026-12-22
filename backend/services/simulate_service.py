import json
import math
from datetime import datetime, timezone

from core.database import read_connection
from core.exceptions import BizError
from core.response import page_result, to_bj_str
from domain.ast_validator import FEATURE_TYPES
from domain.enums import EVENT_TYPES, FAIL_OPEN_EVENTS, FAULT_TYPES
from domain.evaluator import evaluate
from repositories import biz_doc_repo, event_repo, list_repo, rule_repo


def _list_hits(conn, kind, basic):
    subjects = {"user": basic.get("user_id"), "device": basic.get("device_id"), "ip": basic.get("ip")}
    number = basic.get("biz_no")
    if number and kind in ("order_create", "order_pay", "after_sale_apply"):
        find = biz_doc_repo.find_after_sale if kind == "after_sale_apply" else biz_doc_repo.find_order
        doc = find(conn, number)
        if doc:
            subjects.update(phone=doc["shipping_phone"], address=doc["shipping_address"])
    hits = {"black": [], "white": [], "grey": []}
    keys = [(d, v) for d, v in subjects.items() if v]
    for row in list_repo.find_active_entries_for_subjects(conn, keys, datetime.now(timezone.utc).replace(tzinfo=None)):
        hits[row["list_type"]].append(dict(list_entry_id=row["id"], dimension=row["dimension"], value=row["value"]))
    return hits


def run_simulation(payload, current_user):
    kind, f = payload["event_type"], payload["features"]
    fault, basic = payload.get("simulate_fault"), payload.get("event_basic", {})
    if kind not in EVENT_TYPES or fault not in (None, *FAULT_TYPES):
        raise BizError(10002)
    if f.keys() != FEATURE_TYPES.keys():
        raise BizError(10001, "须完整提供 14 项特征")
    for key, value in f.items():
        if FEATURE_TYPES[key] == "bool":
            if type(value) is not bool:
                raise BizError(10001, key + " 须为布尔值")
        elif not (type(value) is int or type(value) is float and math.isfinite(value)):
            raise BizError(10001, key + " 须为有限数字")
    for key, maximum in (("user_id", 32), ("device_id", 64), ("ip", 45), ("biz_no", 40)):
        if basic.get(key) is not None and (not isinstance(basic[key], str) or len(basic[key]) > maximum):
            raise BizError(10001)
    with read_connection() as conn:
        conn.begin()
        rules = [dict(r, conditions=json.loads(r["conditions_json"])) for r in rule_repo.list_enabled_rules(conn, kind)]
        params = rule_repo.get_thresholds(conn)
        thresholds = dict(review=params["review_threshold"], reject=params["reject_threshold"])
        matches = _list_hits(conn, kind, basic)
    rule_set = dict(effective_count=len(rules), effective_rule_version_ids=[r["rule_version_id"] for r in rules],
                    thresholds=thresholds)
    inputs = dict(event_type=kind, features=f, event_basic=basic, sample_event_no=payload.get("sample_event_no"),
                  rule_set=rule_set)
    if fault:
        opened = kind in FAIL_OPEN_EVENTS
        decision, level = ("pass", "low") if opened else ("review", "medium")
        hits, raw, final = [], 0, 0
        basis = dict(matches, grey_score=0, short_circuit=None)
    else:
        result = evaluate(f, rules, matches, thresholds)
        decision, level = result["decision"], result["risk_level"]
        hits, raw, final = result["hit_rules"], result["rule_score_raw"], result["risk_score"]
        basis = result["list_basis"]
    return dict(input=inputs, list_check=dict(black_hit=basis["black"], white_hit=basis["white"],
                grey_hit=basis["grey"], grey_score=basis["grey_score"], short_circuit=basis["short_circuit"]),
                rule_hits=hits, risk_level=level, side_effect="none",
                score=dict(grey_score=basis["grey_score"], rules_score=sum(r["score"] for r in hits),
                           raw_score=raw, capped_score=final, cap_applied=raw > 100),
                decision=dict(decision=decision, degraded=bool(fault and decision == "pass"), simulated_fault=fault,
                              note=("仅展示兜底结论" if fault else "仅展示决策结论") + "，不建案、不写事件流水、不计入大盘"))


def list_samples(event_type=None, keyword=None, page=1, page_size=20):
    if event_type not in (None, *EVENT_TYPES):
        raise BizError(10002)
    with read_connection() as conn:
        conn.begin()
        rows, total = event_repo.list_sample_events(conn, event_type, keyword, page, page_size)
    for row in rows:
        row.update(features=json.loads(row.pop("feature_snapshot")), event_time=to_bj_str(row["event_time"]))
    return page_result(rows, total, page, page_size)
