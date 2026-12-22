import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from ipaddress import IPv4Address

import pymysql

from core import config
from core.database import read_connection, transaction
from core.exceptions import BizError
from core.response import BJ_TZ, fmt_money, from_bj_str, to_bj_str
from domain.enums import EVENT_TYPES, FAIL_OPEN_EVENTS, FAULT_TYPES, RISK_LEVEL_RANK
from domain.evaluator import evaluate
from domain.hash_util import calc_request_hash
from repositories import biz_doc_repo as docs
from repositories import case_repo, event_repo, list_repo, rule_repo, subject_repo
from repositories.event_repo import budgeted_read

logger = logging.getLogger("risk")
_FIELDS = {
    "login": ("login_channel",),
    "coupon_receive": ("coupon_record_no", "coupon_code", "coupon_name", "face_value", "expire_at"),
    "order_create": ("order_no", "product_name", "category", "amount", "shipping_address", "shipping_phone"),
    "order_pay": ("order_no", "pay_amount", "pay_method"),
    "after_sale_apply": ("after_sale_no", "order_no", "refund_amount", "refund_reason", "shipping_phone",
                         "shipping_address"),
}
_AMOUNTS = {"coupon_receive": "face_value", "order_create": "amount", "order_pay": "pay_amount",
            "after_sale_apply": "refund_amount"}
_ENUMS = {"login_channel": ("app", "mini_program", "web"), "pay_method": ("alipay", "wechat", "bank_card"),
          "refund_reason": ("not_received", "damaged", "quality_issue", "other")}


class _ReplayDetected(Exception):
    pass


def _validate_event(payload: dict) -> dict:
    def text(field, limit, minimum=1):
        value = payload.get(field)
        if not isinstance(value, str) or not minimum <= len(value) <= limit or not value.strip():
            raise BizError(10001, field + " 缺失或长度非法")
        return value

    kind = text("event_type", 32)
    if kind not in EVENT_TYPES:
        raise BizError(10002)
    if payload.get("simulate_fault") not in (None, *FAULT_TYPES):
        raise BizError(10002)
    text("event_no", 32)
    for key, limit in (("user_id", 32), ("device_id", 64)):
        if not re.fullmatch("[A-Z0-9-]+", text(key, limit)):
            raise BizError(10001, key + " 格式非法")
    try:
        IPv4Address(text("ip", 15))
    except ValueError:
        raise BizError(10001, "IP 地址非法") from None
    t = from_bj_str(text("event_time", 19))
    if t.year < 1000:
        raise BizError(10001, "事件时间超出范围")
    keys = ("event_no", "event_type", "user_id", "device_id", "ip", "event_time", *_FIELDS[kind])
    raw = {k: payload[k] for k in keys if k in payload}
    for field in _FIELDS[kind]:
        if field in _ENUMS:
            if text(field, 32) not in _ENUMS[field]:
                raise BizError(10002, field + " 枚举非法")
        elif field in ("product_name", "coupon_name"):
            if payload.get(field) is not None:
                text(field, 128)
        elif field == "expire_at":
            if payload.get(field) is not None and from_bj_str(text(field, 19)) <= t:
                raise BizError(10001, "券到期时间必须晚于事件时间")
        elif field == "shipping_phone":
            if not re.fullmatch("[0-9]{11}", text(field, 11)):
                raise BizError(10001, "收货手机号必须为 11 位数字")
        elif field == "shipping_address":
            text(field, 255, 2)
        elif field == _AMOUNTS.get(kind):
            amount = text(field, 32)
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", amount) or not 0 < Decimal(amount) < 10**10:
                raise BizError(10001, "金额须为正数且最多两位小数")
        else:
            text(field, 64 if field == "category" else 40)

    event = dict(raw, event_time=t, event_time_utc=t, phone=raw.get("shipping_phone"),
                 address=raw.get("shipping_address"), buyer_no=raw["user_id"], device_no=raw["device_id"],
                 request_hash=calc_request_hash(raw), raw_request_json=json.dumps(raw, ensure_ascii=False),
                 biz_no=raw.get("after_sale_no") or raw.get("order_no") or raw.get("coupon_record_no"),
                 subject_amount=fmt_money(raw.get(_AMOUNTS.get(kind))))
    if kind == "coupon_receive":
        try:
            event["expire_at"] = from_bj_str(raw["expire_at"]) if raw.get("expire_at") else t + timedelta(days=30)
        except OverflowError:
            raise BizError(10001, "券到期时间超出范围") from None
    return event


def _create_document(conn, e):
    kind = e["event_type"]
    if kind == "login":
        return None
    buyer, device, ip, t = e["user_id"], e["device_id"], e["ip"], e["event_time"]
    if kind == "coupon_receive":
        return docs.create_coupon(conn, e["biz_no"], buyer, device, ip, e["coupon_code"],
                                  e.get("coupon_name") or e["coupon_code"], e["subject_amount"], e["expire_at"], t)
    if kind == "order_create":
        return docs.create_order(conn, e["biz_no"], buyer, device, ip, e.get("product_name") or e["category"],
                                 e["category"], e["subject_amount"], e["address"], e["phone"], t)
    order = docs.find_order(conn, e["order_no"])
    if not order:
        raise BizError(20003)
    if kind == "order_pay":
        return order["id"]
    return docs.create_after_sale(conn, e["biz_no"], order["id"], buyer, device, ip, e["subject_amount"],
                                  e["refund_reason"], e["address"], e["phone"], t)


def _accept(event):
    with transaction() as conn:
        buyer = subject_repo.find_buyer_by_no(conn, event["buyer_no"])
        if not buyer:
            # 已受理的编号被改成不存在的买家时仍须报告同号异内容。
            previous = event_repo.find_event_by_no(conn, event["event_no"])
            if previous and previous["request_hash"] != event["request_hash"]:
                raise BizError(20001)
            raise BizError(20002)
        device = subject_repo.ensure_device(conn, event["device_no"], event["event_time"])
        event.update(user_id=buyer["id"], device_id=device["id"])
        try:
            event["id"] = event_repo.insert_event_t1(conn, event)
        except pymysql.IntegrityError as exc:
            if exc.args[0] == 1062 and "uk_event_no" in str(exc):
                raise _ReplayDetected from None
            raise
        try:
            event["doc_id"] = _create_document(conn, event)
        except pymysql.IntegrityError as exc:
            if exc.args[0] == 1062:
                raise BizError(10001, "业务单据编号重复") from None
            raise


def _build_list_hits(conn, event, now_utc):
    subjects = {"user": event["buyer_no"], "device": event["device_no"], "ip": event["ip"],
                "phone": event["phone"], "address": event["address"]}
    hits = {"black": [], "white": [], "grey": []}
    keys = [(k, v) for k, v in subjects.items() if v]
    for r in list_repo.find_active_entries_for_subjects(conn, keys, now_utc):
        hits[r["list_type"]].append(dict(list_entry_id=r["id"], dimension=r["dimension"], value=r["value"]))
    return hits


def _create_or_merge_case(conn, event, ev_decision, risk_level, risk_score, now_utc):
    if ev_decision == "pass":
        return None, None, False
    buyer, kind, t = event["user_id"], event["event_type"], event["event_time"]
    subject_repo.find_buyer_by_id_for_update(conn, buyer)
    reject = ev_decision == "reject"
    if not reject:
        candidate = case_repo.find_merge_candidate_for_update(conn, buyer, kind, t)
        if candidate:
            level = max(candidate["risk_level"], risk_level, key=RISK_LEVEL_RANK.__getitem__)
            case_repo.append_event_to_case(conn, candidate["id"], level, risk_score, t)
            return candidate["id"], candidate["case_no"], False
    conclusion = "auto_reject" if reject else None
    for _ in range(5):
        stamp = now_utc.replace(tzinfo=timezone.utc).astimezone(BJ_TZ)
        number = f"CASE{stamp:%Y%m%d%H%M%S}" + secrets.token_hex(2)[:3]
        try:
            case_id = case_repo.insert_case(conn, number, buyer, kind,
                "system_auto_reject" if reject else "system_review", "resolved" if reject else "pending_review",
                risk_level, risk_score, 1, t, t, conclusion, conclusion, now_utc if reject else None)
            return case_id, number, True
        except pymysql.IntegrityError as exc:
            if exc.args[0] != 1062 or "uk_case_no" not in str(exc):
                raise
    raise RuntimeError("案件编号分配失败")


def _apply_biz_linkage_t2(conn, event, decision):
    kind, doc_id = event["event_type"], event.get("doc_id")
    if decision == "pass":
        if kind == "login":
            subject_repo.insert_login_history(conn, event["user_id"], event["id"], event["device_id"],
                                              event["ip"], event["event_time"])
        elif kind == "order_pay":
            docs.mark_order_paid(conn, doc_id)
        return "normal"
    held = decision == "review"
    if doc_id is not None:
        if kind == "coupon_receive":
            docs.update_coupon_status(conn, doc_id, "suspended" if held else "invalid_by_risk")
        elif kind == "after_sale_apply":
            docs.update_after_sale_status(conn, doc_id, "suspended" if held else "rejected_by_risk")
        elif kind in ("order_create", "order_pay"):
            docs.switch_order_status(conn, doc_id, "suspended" if held else "cancelled_by_risk", set_pre_risk=True)
    return "suspended" if held else "blocked"


def _build_ingest_result(event_id, idempotent_replay, conn=None):
    if conn is None:
        with read_connection() as reader:
            return _build_ingest_result(event_id, idempotent_replay, reader)
    row = event_repo.get_ingest_result(conn, event_id)
    if not row:
        raise BizError(50001)
    row.update(event_time=to_bj_str(row["event_time"]), degraded=bool(row["degraded"]),
               case_created=bool(row["case_created"]), fault_type=row["fault_type"] or "none",
               idempotent_replay=idempotent_replay)
    return row


def _idempotent_response(conn, event_row):
    return _build_ingest_result(event_row["id"], True, conn)


def _decide(event):
    start = time.monotonic()
    deadline = start + config.DECISION_BUDGET_MS / 1000
    eid = event["id"]
    with transaction() as conn:
        locked = event_repo.claim_event_for_fallback(conn, eid)
        if not locked:
            raise RuntimeError("事件不存在")
        if locked["decision"] is not None:
            raise _ReplayDetected
        features = event_repo.collect_features(conn, event, deadline)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        hits = budgeted_read(conn, deadline, _build_list_hits, event, now)
        rows = budgeted_read(conn, deadline, rule_repo.list_enabled_rules, event["event_type"])
        rules = [dict(r, conditions=json.loads(r["conditions_json"])) for r in rows]
        limits = budgeted_read(conn, deadline, rule_repo.get_thresholds)
        result = evaluate(features, rules, hits,
                          {"review": limits["review_threshold"], "reject": limits["reject_threshold"]})
        end = time.monotonic()
        if end > deadline:
            raise TimeoutError
        decision = result["decision"]
        level, score = result["risk_level"], result["risk_score"]
        case_id, _, created = _create_or_merge_case(conn, event, decision, level, score, now)
        status = _apply_biz_linkage_t2(conn, event, decision)
        if not event_repo.update_event_decision_t2(
                conn, eid, decision, score, result["rule_score_raw"], level,
                json.dumps(features), json.dumps(result["list_basis"]), json.dumps(result["hit_rules"]),
                json.dumps(result["rule_version_ids"]), json.dumps(result["thresholds"]),
                int((end - start) * 1000), case_id, created, decision, status):
            raise _ReplayDetected
        for hit in result["hit_rules"]:
            event_repo.insert_event_hit(conn, eid, hit["rule_id"], hit["rule_code"], hit["rule_name"],
                hit["rule_version_id"], hit["score"], json.dumps(hit["matched_groups"]), event["event_time"])


def _apply_fallback_t3(event_id, fault_type):
    start = time.monotonic()
    try:
        with transaction() as conn:
            row = event_repo.claim_event_for_fallback(conn, event_id)
            if not row:
                raise BizError(50003)
            if row["decision"] is not None:
                raise _ReplayDetected
            opened = row["event_type"] in FAIL_OPEN_EVENTS
            decision, level = ("pass", "low") if opened else ("review", "medium")
            case_id, _, created = _create_or_merge_case(
                conn, row, decision, level, 0, datetime.now(timezone.utc).replace(tzinfo=None))
            if not opened:
                find = docs.find_order_for_update if row["event_type"] == "order_pay" else docs.find_after_sale_for_update
                doc = find(conn, row["biz_no"])
                row["doc_id"] = doc["id"] if doc else None
            status = _apply_biz_linkage_t2(conn, row, decision)
            if not event_repo.update_event_fallback_t3(conn, event_id, decision, level, opened, fault_type,
                    int((time.monotonic() - start) * 1000), case_id, created, decision, status):
                raise _ReplayDetected
    except _ReplayDetected:
        return _build_ingest_result(event_id, True)
    except Exception as exc:
        logger.error("stage=T3 event_id=%s error=%s", event_id, type(exc).__name__)
        raise BizError(50003) from None
    return _build_ingest_result(event_id, False)


def _is_timeout(exc):
    return (isinstance(exc, TimeoutError) or
            isinstance(exc, pymysql.OperationalError) and exc.args[:1] in ((3024,), (2013,)) or
            "timeout" in str(exc).lower())


def ingest_event(payload, current_user, request_id):
    event = _validate_event(payload)
    try:
        _accept(event)
    except _ReplayDetected:
        # T1 已回滚，重新获取一致性快照。
        with read_connection() as conn:
            existing = event_repo.find_event_by_no(conn, event["event_no"])
            if not existing:
                logger.error("stage=T1 error=MissingDuplicateEvent")
                raise BizError(50001)
            if existing["request_hash"] != event["request_hash"]:
                raise BizError(20001)
            if existing["decision"] is None:
                raise BizError(40003)
            return _idempotent_response(conn, existing)
    except pymysql.MySQLError:
        raise BizError(50002) from None

    fault = payload.get("simulate_fault")
    if config.FAULT_INJECT_ENABLED and fault:
        return _apply_fallback_t3(event["id"], fault)
    try:
        _decide(event)
    except _ReplayDetected:
        return _build_ingest_result(event["id"], True)
    except Exception as exc:
        logger.warning("stage=T2 event_id=%s error=%s", event["id"], type(exc).__name__)
        return _apply_fallback_t3(event["id"], "timeout" if _is_timeout(exc) else "exception")
    return _build_ingest_result(event["id"], False)
