import time
from datetime import timedelta
from ipaddress import IPv4Address

from core.database import execute, execute_insert, query_all, query_one, set_session_max_execution_time
from domain.ast_validator import FEATURE_DEFAULTS
from repositories import subject_repo


def insert_event_t1(conn, row):
    return execute_insert(conn, """
        INSERT INTO risk_event (event_no, request_hash, event_type, user_id, device_id, ip, phone, address,
        event_time, biz_no, subject_amount, raw_request_json, current_decision, biz_status, degraded) VALUES
        (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, 'normal', 0)""",
        (row["event_no"], row["request_hash"], row["event_type"], row["user_id"], row["device_id"],
         row["ip"], row["phone"], row["address"], row["event_time"], row["biz_no"], row["subject_amount"],
         row["raw_request_json"]))


def find_event_by_no(conn, event_no):
    return query_one(conn, """
        SELECT id, event_no, request_hash, event_type, user_id, device_id, ip, event_time, biz_no,
        subject_amount, decision, current_decision, risk_score, rule_score_raw, risk_level, degraded,
        fault_type, case_id, case_created, biz_status, biz_updated_at, judge_ms, judged_at FROM risk_event
        WHERE event_no = %s LIMIT 1""",
        (event_no,))


def claim_event_for_fallback(conn, event_id):
    return query_one(conn, """
        SELECT id, event_no, event_type, user_id, device_id, ip, event_time, biz_no, decision,
        current_decision, risk_score, rule_score_raw, risk_level, degraded, fault_type, case_id,
        case_created, biz_status, judge_ms FROM risk_event WHERE id = %s FOR UPDATE""",
        (event_id,))


def update_event_decision_t2(conn, event_id, decision, risk_score, rule_score_raw, risk_level,
        feature_snapshot, list_basis, hit_detail, rule_version_ids, thresholds, judge_ms, case_id,
        case_created, current_decision, biz_status):
    return execute(conn, """
        UPDATE risk_event SET decision = %s, risk_score = %s, rule_score_raw = %s, risk_level = %s,
        feature_snapshot = %s, list_basis = %s, hit_detail = %s, rule_version_ids = %s, thresholds = %s,
        degraded = 0, fault_type = NULL, judge_ms = %s, fallback_ms = NULL, judged_at = UTC_TIMESTAMP(3),
        case_id = %s, case_created = %s, current_decision = %s, biz_status = %s, biz_updated_at =
        UTC_TIMESTAMP(3) WHERE id = %s AND decision IS NULL""",
        (decision, risk_score, rule_score_raw, risk_level, feature_snapshot, list_basis, hit_detail,
         rule_version_ids, thresholds, judge_ms, case_id, case_created, current_decision, biz_status,
         event_id))


def update_event_fallback_t3(conn, event_id, decision, risk_level, degraded, fault_type, fallback_ms,
        case_id, case_created, current_decision, biz_status):
    return execute(conn, """
        UPDATE risk_event SET decision = %s, risk_score = NULL, rule_score_raw = NULL, risk_level = %s,
        degraded = %s, fault_type = %s, fallback_ms = %s, judged_at = UTC_TIMESTAMP(3), case_id = %s,
        case_created = %s, current_decision = %s, biz_status = %s, biz_updated_at = UTC_TIMESTAMP(3) WHERE id
        = %s AND decision IS NULL""",
        (decision, risk_level, degraded, fault_type, fallback_ms, case_id, case_created, current_decision,
         biz_status, event_id))


def insert_event_hit(conn, event_id, rule_id, rule_code, rule_name, rule_version_id, score,
        matched_groups, event_time):
    return execute_insert(conn, """
        INSERT INTO event_hits (event_id, rule_id, rule_code, rule_name, rule_version_id, score,
        matched_groups, event_time) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (event_id, rule_id, rule_code, rule_name, rule_version_id, score, matched_groups, event_time))


def get_ingest_result(conn, event_id):
    return query_one(conn, """
        SELECT e.id AS event_id,e.event_no,e.event_type,e.event_time,e.biz_no,e.user_id AS buyer_id,
               b.buyer_no,e.device_id,d.device_no,e.decision,e.current_decision,e.risk_score,
               e.risk_level,e.case_created,e.case_id,c.case_no,e.degraded,e.fault_type
        FROM risk_event e JOIN buyers b ON b.id=e.user_id JOIN devices d ON d.id=e.device_id
        LEFT JOIN risk_case c ON c.id=e.case_id WHERE e.id=%s AND e.decision IS NOT NULL""", (event_id,))


def budgeted_read(conn, deadline, read, *args):
    remaining = deadline - time.monotonic()
    if remaining < 0:
        raise TimeoutError
    try:
        set_session_max_execution_time(conn, max(1, min(1000, int(remaining * 1000))))
        if time.monotonic() > deadline:
            raise TimeoutError
        result = read(conn, *args)
        if time.monotonic() > deadline:
            raise TimeoutError
        return result
    finally:
        set_session_max_execution_time(conn, 0)


def collect_features(conn, event: dict, deadline_mono: float) -> dict:
    t = event["event_time"]
    buyer, device, ip = event["user_id"], event["device_id"], event["ip"]
    hour, day = t - timedelta(hours=1), t - timedelta(days=1)
    month = t - timedelta(days=30)

    def scalar(sql, *args):
        row = budgeted_read(conn, deadline_mono, query_one, sql, args)
        return row["v"] if row else 0

    features = FEATURE_DEFAULTS.copy()
    features["user_reg_age_hours"] = scalar(
        "SELECT GREATEST(0,TIMESTAMPDIFF(HOUR,reg_time,%s)) AS v FROM buyers WHERE id=%s", t, buyer)
    for dimension, key, subject in (("device", "device_id", device), ("ip", "reg_ip", ip)):
        count = scalar("SELECT COUNT(*) AS v FROM buyers WHERE " + key +
                       "=%s AND reg_time>%s AND reg_time<=%s", subject, day, t)
        features["same_" + dimension + "_reg_users_24h"] = count or 1

    # 以下维度和条件均来自固定映射，窗口包含已提交的 T1，不过滤判定状态。
    for name, column, subject, kind, start in (
        ("same_device_coupon_cnt_1h", "device_id", device, "coupon_receive", hour),
        ("same_ip_coupon_cnt_1h", "ip", ip, "coupon_receive", hour),
        ("same_user_coupon_cnt_1h", "user_id", buyer, "coupon_receive", hour),
        ("same_device_order_cnt_1h", "device_id", device, "order_create", hour),
        ("same_user_order_pay_cnt_1h", "user_id", buyer, "order_pay", hour),
    ):
        features[name] = scalar("SELECT COUNT(*) AS v FROM risk_event WHERE " + column +
                                "=%s AND event_type=%s AND event_time>%s AND event_time<=%s",
                                subject, kind, start, t)
    features["same_user_unpaid_order_cnt_24h"] = scalar("""
        SELECT COUNT(*) AS v FROM orders WHERE buyer_id=%s AND status='created'
        AND created_at>%s AND created_at<=%s""", buyer, day, t)
    geo = budgeted_read(conn, deadline_mono, subject_repo.find_ip_geo, int(IPv4Address(ip))) or {}
    city = geo.get("city")
    last = budgeted_read(conn, deadline_mono, subject_repo.latest_login_city, buyer, t, event["id"])
    features["same_user_login_ip_city_diff"] = bool(last and city and city != "未知" and city != last)
    features["is_proxy_or_idc_ip"] = geo.get("ip_type") in ("proxy", "idc")
    if event.get("address"):
        features["same_address_refund_users_30d"] = scalar("""
            SELECT COUNT(DISTINCT user_id) AS v FROM risk_event WHERE address=%s
            AND event_type='after_sale_apply' AND event_time>%s AND event_time<=%s""", event["address"], month, t)
    if event.get("phone"):
        refunds = scalar("""SELECT COUNT(*) AS v FROM risk_event WHERE phone=%s AND event_type='after_sale_apply'
                           AND event_time>%s AND event_time<=%s""", event["phone"], day, t)
        orders = scalar("""SELECT COUNT(*) AS v FROM orders WHERE shipping_phone=%s
                          AND created_at>%s AND created_at<=%s""", event["phone"], month, t)
        features["same_phone_refund_rate_24h"] = round(refunds / orders, 2) if orders else 0.0
    features["same_user_high_value_refund_cnt_7d"] = scalar("""
        SELECT COUNT(*) AS v FROM risk_event WHERE user_id=%s AND event_type='after_sale_apply'
        AND subject_amount>=1000 AND event_time>%s AND event_time<=%s""", buyer, t - timedelta(days=7), t)
    return features


def list_events_by_case(conn, case_id):
    return query_all(conn, """SELECT e.id AS event_id,e.event_no,e.event_type,e.event_time,e.device_id,d.device_no,
        e.ip,e.biz_no,e.subject_amount,e.decision,e.current_decision,e.risk_score,e.risk_level,e.degraded,
        e.fault_type,e.biz_status,e.biz_updated_at,e.judged_at,e.judge_ms,e.feature_snapshot,e.list_basis,
        e.rule_version_ids,e.thresholds,COALESCE(o.status,p.status,a.status) AS doc_status,
        COALESCE(o.amount,p.face_value,a.refund_amount) AS amount,o.pay_status,p.expire_at,parent.order_no
        FROM risk_event e JOIN devices d ON d.id=e.device_id
        LEFT JOIN orders o ON e.event_type IN ('order_create','order_pay') AND o.order_no=e.biz_no
        LEFT JOIN coupon_records p ON e.event_type='coupon_receive' AND p.coupon_record_no=e.biz_no
        LEFT JOIN after_sales a ON e.event_type='after_sale_apply' AND a.after_sale_no=e.biz_no
        LEFT JOIN orders parent ON parent.id=a.order_id
        WHERE e.case_id=%s ORDER BY e.event_time,e.id""", (case_id,))


def case_hits(conn, case_id):
    return query_all(conn, """SELECT h.event_id,h.rule_id,h.rule_code,h.rule_name,h.rule_version_id,
        v.version,h.score,h.matched_groups FROM event_hits h JOIN risk_event e ON e.id=h.event_id
        JOIN rule_version v ON v.id=h.rule_version_id WHERE e.case_id=%s ORDER BY h.id""", (case_id,))


def lock_case_events(conn, case_id):
    return query_all(conn, """SELECT id,event_no,event_type,user_id,device_id,ip,phone,address,event_time,
        biz_no,biz_status FROM risk_event WHERE case_id=%s ORDER BY id FOR UPDATE""", (case_id,))


def update_case_events(conn, case_id, passed):
    execute(conn, """UPDATE risk_event SET current_decision=%s,biz_status=%s,biz_updated_at=UTC_TIMESTAMP(3)
        WHERE case_id=%s""", ("pass" if passed else "reject", "released" if passed else "blocked", case_id))


def other_restriction(conn, case_id, number, types):
    return query_one(conn, """SELECT id FROM risk_event WHERE biz_no=%s AND event_type IN %s
        AND (case_id IS NULL OR case_id<>%s) AND biz_status IN ('blocked','suspended') LIMIT 1 FOR UPDATE""",
        (number, types, case_id))


def login_for_update(conn, event_id):
    return query_one(conn, """SELECT id,user_id,device_id,ip,event_time FROM risk_event
        WHERE id=%s AND event_type='login' FOR UPDATE""", (event_id,))
