import json
import logging
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pymysql

from core import config
from core.database import read_connection, transaction, write_transaction
from core.exceptions import BizError
from core.response import fmt_money, from_bj_str, mask_phone, page_result, to_bj_str
from domain.enums import CASE_SOURCES, CASE_STATUSES, EVENT_TYPES, LIST_DIMENSIONS, RISK_LEVELS
from repositories import biz_doc_repo as docs, list_repo
from repositories import case_repo as repo, event_repo, rule_repo, subject_repo
from services import audit_service

_OBJECT = {"coupon_receive": "coupon", "order_pay": "order", "order_create": "order",
           "after_sale_apply": "after_sale", "login": "login"}


def _view(row):
    return {k: to_bj_str(v) if isinstance(v, datetime) else v for k, v in row.items()}


def _pick(row, *keys):
    return _view({key: row[key] for key in keys})


def list_cases(filters, page, page_size, current_user):
    filters = filters.copy()
    for key, choices in (("quick_view", ("pending", "my_reviewing", "resolved_auto_reject", "all")),
                         ("source", CASE_SOURCES), ("event_type", EVENT_TYPES), ("risk_level", RISK_LEVELS)):
        if filters.get(key) is not None and filters[key] not in choices:
            raise BizError(10002)
    if not filters.get("quick_view"):
        states = filters.get("status")
        filters["status"] = tuple(states.split(",")) if states is not None else CASE_STATUSES[:3]
        if not set(filters["status"]).issubset(CASE_STATUSES):
            raise BizError(10002)
    for key in ("trigger_time_start", "trigger_time_end"):
        if filters.get(key) is not None:
            filters[key] = from_bj_str(filters[key])
    if filters.get("trigger_time_end"):
        filters["trigger_time_end"] = filters["trigger_time_end"].replace(microsecond=999000)
        if filters.get("trigger_time_start") and filters["trigger_time_start"] > filters["trigger_time_end"]:
            raise BizError(10001)
    with read_connection() as conn:
        conn.begin()
        rows, total = repo.list_cases(conn, filters, page, page_size, current_user.id)
        counts = dict.fromkeys(CASE_STATUSES, 0)
        for row in repo.count_cases_by_status(conn, filters):
            counts[row["status"]] = row["n"]
        counts["all"] = sum(counts.values())
        return dict(page_result([_view(row) for row in rows], total, page, page_size), counts=counts)


def _graph(conn, buyer_id, buyer_no):
    facts, related = subject_repo.query_one_hop_relations(conn, buyer_id)
    entities, peers, links = {}, {}, defaultdict(dict)
    root = "buyer:" + buyer_no

    def node(kind, value, count, moment, relations):
        return dict(node_id=kind + ":" + value, node_type=kind, value=value, label=value, event_count=count,
                    last_related_at=moment, relation_types=relations, is_center=False)

    center = node("buyer", buyer_no, sum(f["id"] is not None for f in facts),
                  max(f["moment"] for f in facts), [])
    center["is_center"] = True
    for fact in facts:
        for dim in ("device", "ip", "address", "phone"):
            value = fact[dim]
            if not value:
                continue
            key = dim + ":" + value
            entity = entities.setdefault(key, node(dim, value, 0, fact["moment"], ["same_" + dim]))
            entity["last_related_at"] = max(entity["last_related_at"], fact["moment"])
            if fact["id"] is not None:
                entity["event_count"] += 1
            links[root][key] = entity["event_count"]
    for row in related:
        name, dim, moment = row["buyer_no"], row["dimension"], row["last_event_time"]
        key = dim + ":" + row["val"]
        if key not in entities:
            continue
        peer = peers.setdefault(name, node("buyer", name, 0, moment, []))
        peer["relation_types"].append("same_" + dim)
        peer["event_count"] += row["relation_count"]
        peer["last_related_at"] = max(peer["last_related_at"], moment)
        links[peer["node_id"]][key] = row["relation_count"]
        entities[key]["event_count"] += row["relation_count"]
        entities[key]["last_related_at"] = max(entities[key]["last_related_at"], moment)

    def rank(n):
        return (-len(n["relation_types"]), -n["event_count"],
                -n["last_related_at"].replace(tzinfo=timezone.utc).timestamp(), n["node_id"])

    selected = {root: center}
    for peer in sorted(peers.values(), key=rank):
        paths = links[peer["node_id"]]
        shared = next((k for k in paths if k in selected), None)
        if len(selected) + (1 if shared else 2) > config.GRAPH_MAX_NODES:
            continue
        if not shared:
            key = min(paths, key=lambda k: rank(entities[k]))
            selected[key] = entities[key]
        selected[peer["node_id"]] = peer
    for entity in sorted(entities.values(), key=rank):
        if len(selected) >= config.GRAPH_MAX_NODES:
            break
        selected[entity["node_id"]] = entity
    edges = [dict(source=src, target=dst, relation_type=entities[dst]["relation_types"][0], event_count=count)
             for src, paths in links.items() if src in selected for dst, count in paths.items() if dst in selected]
    total = 1 + len(peers) + len(entities)
    return dict(center=_pick(center, "node_id", "node_type", "label"), nodes=[_view(n) for n in selected.values()],
                edges=edges, total_nodes=total, truncated=total > len(selected))


def _events(conn, case, active, thresholds):
    rows = event_repo.list_events_by_case(conn, case["case_id"])
    hits = defaultdict(list)
    for h in event_repo.case_hits(conn, case["case_id"]):
        h["matched_groups"] = json.loads(h["matched_groups"])
        hits[h.pop("event_id")].append(h)
    ids = set()
    for row in rows:
        for key in ("feature_snapshot", "list_basis", "rule_version_ids", "thresholds"):
            if row[key] is not None:
                row[key] = json.loads(row[key])
        ids.update(row["rule_version_ids"] or [])
    versions = {}
    for v in rule_repo.list_version_snapshots(conn, ids):
        v.update(enabled=bool(v["enabled"]), conditions=json.loads(v.pop("conditions_json")))
        versions[v["rule_version_id"]] = v
    current_ids = {r["rule_version_id"] for r in active}
    for row in rows:
        frozen = row["rule_version_ids"]
        doc = {k: row.pop(k) for k in ("amount", "expire_at", "pay_status", "order_no")}
        status = row.pop("doc_status")
        if status:
            doc.update(biz_type=_OBJECT[row["event_type"]], biz_no=row["biz_no"], status=status,
                       amount=fmt_money(doc["amount"]))
        row.update(subject_amount=fmt_money(row["subject_amount"]), degraded=bool(row["degraded"]),
                   biz_doc=_view(doc) if status else None, hit_rules=hits[row["event_id"]],
                   rule_snapshot=[versions[i] for i in frozen or [] if i in versions],
                   version_diff_warning=frozen is not None and row["thresholds"] is not None and
                   (set(frozen) != current_ids or row["thresholds"] != thresholds))
    return [_view(row) for row in rows]


def _confirmation(conn, case_id, pending_only=False):
    row = repo.find_confirmation(conn, case_id, pending_only)
    if row:
        row["items"] = json.loads(row["items"] or "[]")
        return _view(row)


def _recovery(conn, case_id):
    row = repo.latest_recovery(conn, case_id)
    if row:
        row.update(status=row["overall_result"] or "in_progress", items=[_view(i) for i in row["items"]])
        return _view(row)


def _profile(conn, buyer_id, events):
    profile = subject_repo.buyer_profile(conn, buyer_id)
    profile.update(subject_repo.count_buyer_recent_events(conn, buyer_id))
    features = [e["feature_snapshot"] for e in events if e["feature_snapshot"]]
    tags = []
    if any(f["user_reg_age_hours"] < 24 for f in features):
        tags.append("新注册账号")
    if any(f["same_device_reg_users_24h"] >= 3 for f in features):
        tags.append("设备聚集")
    if any(f["same_address_refund_users_30d"] >= 3 for f in features):
        tags.append("地址高频退款")
    if any((e["list_basis"] or {}).get("black") for e in events):
        tags.append("黑名单")
    return dict(_view(profile), phone_masked=mask_phone(profile["phone"]), risk_tags=tags)


def get_case_detail(case_no, current_user):
    with read_connection() as conn:
        conn.begin()
        case = repo.find_case(conn, case_no)
        if not case:
            raise BizError(30001)
        case_id = case["case_id"]
        active = rule_repo.list_enabled_rules(conn, case["event_type"])
        limits = rule_repo.get_thresholds(conn)
        thresholds = dict(review=limits["review_threshold"], reject=limits["reject_threshold"])
        events = _events(conn, case, active, thresholds)
        first = events[0]
        frozen = first["thresholds"] or {}
        summary = _pick(case, "original_conclusion", "final_conclusion", "last_reopen_by_name", "last_reopen_reason")
        summary.update(original_risk_score=first["risk_score"], original_risk_level=first["risk_level"],
                       current_risk_score=case["risk_score"], current_risk_level=case["risk_level"],
                       is_reopened=case["current_round"] > 1,
                       snapshot_rule_version=max((r["version"] for r in first["rule_snapshot"]), default=None),
                       snapshot_review_threshold=frozen.get("review"), snapshot_reject_threshold=frozen.get("reject"),
                       current_rule_version=max((r["version"] for r in active), default=None),
                       current_review_threshold=thresholds["review"], current_reject_threshold=thresholds["reject"])
        return dict(case=_view(case), summary=summary, user_profile=_profile(conn, case["buyer_id"], events),
                    events=events, graph=_graph(conn, case["buyer_id"], case["buyer_no"]),
                    actions=[_view(a) for a in repo.list_case_actions(conn, case_id)],
                    recovery_batch=_recovery(conn, case_id), pending_blacklist_confirm=_confirmation(conn, case_id, True))


def list_case_audit_trail(case_no, page, page_size):
    with read_connection() as conn:
        case = repo.find_case(conn, case_no)
        if not case:
            raise BizError(30001)
    return audit_service.list_object_audit("case", case["case_no"], page, page_size)


def _lock(conn, case_no, round_no=None, archive=False):
    row = repo.find_case_for_update(conn, case_no)
    if not row:
        raise BizError(30001)
    if row["status"] == "archived" and not archive:
        raise BizError(30007)
    if round_no is not None and row["current_round"] != round_no:
        raise BizError(40001)
    return row


def _owner(row, user):
    if row["status"] != "reviewing":
        raise BizError(30002)
    if row["claimed_by"] != user.id:
        raise BizError(40002)


def _status(conn, case_no, *keys):
    return _pick(repo.find_case(conn, case_no), "case_id", "case_no", "status", "current_round", *keys)


def claim_case(case_no, round_no, current_user):
    with write_transaction() as conn:
        row = _lock(conn, case_no, round_no)
        if row["last_reopen_by"] == current_user.id:
            raise BizError(30008)
        if row["status"] != "pending_review":
            raise BizError(40002 if row["status"] == "reviewing" and row["claimed_by"] != current_user.id else 30002)
        if not repo.claim_case(conn, case_no, round_no, current_user.id):
            raise BizError(40002)
        return _status(conn, case_no, "claimed_by", "claimed_by_name", "claimed_at")


def release_case(case_no, round_no, reason, current_user):
    with write_transaction() as conn:
        _owner(_lock(conn, case_no, round_no), current_user)
        if not repo.release_case(conn, case_no, round_no, current_user.id):
            raise BizError(40002)
        result = _status(conn, case_no, "claimed_by", "claimed_at")
    if reason:
        logging.getLogger("risk").info("stage=release case_id=%s user_id=%s reason_length=%s",
                                       result["case_id"], current_user.id, len(reason))
    return result


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _record(conn, row, user, request_id, action, reason, result, conclusion=None, targets=None, candidates=None):
    before = _pick(row, "case_no", "status", "current_round", "original_conclusion", "final_conclusion", "claimed_by")
    data = dict(case_id=row["id"], round_no=result["current_round"], action=action, conclusion=conclusion,
                targets=json.dumps(targets) if targets else None, user_id=user.id, username=user.username,
                reason=reason, before=json.dumps(before), after=json.dumps(result),
                confirm_status="pending" if candidates else "not_required",
                candidates=json.dumps(candidates) if candidates is not None else None)
    action_id = repo.insert_case_action(conn, data)
    audit_service.append_audit(conn, action, user, "case", row["case_no"], before, result, reason, request_id)
    return action_id


def _reason(payload):
    value = payload["reason"].strip()
    if len(value) < 2:
        raise BizError(10001)
    return value


def _objects(events):
    objects = {}
    for e in events:
        key = (_OBJECT[e["event_type"]], e["biz_no"] or e["event_no"])
        objects.setdefault(key, e)
    return dict(sorted(objects.items()))


def _document(conn, kind, number):
    return {"order": docs.find_order_for_update, "coupon": docs.find_coupon_for_update,
            "after_sale": docs.find_after_sale_for_update}[kind](conn, number)


def _recover_one_item(conn, case_id, kind, number, event_id):
    if kind == "login":
        login = event_repo.login_for_update(conn, event_id)
        if not login:
            return "failed", "登录事件不存在"
        if subject_repo.insert_login_history(conn, login["user_id"], event_id, login["device_id"],
                                             login["ip"], login["event_time"]):
            return "recovered", None
        return "not_required", "已有成功登录记录"

    doc = _document(conn, kind, number)
    if not doc:
        return "failed", "业务对象不存在"
    types = tuple(k for k, v in _OBJECT.items() if v == kind)
    if event_repo.other_restriction(conn, case_id, number, types):
        return "not_required", "仍被其他未解除的风控事件锁定"
    state = doc["status"]
    if kind == "order":
        if state == "closed_timeout":
            return "failed", "订单已超时关闭"
        if state in ("created", "completed", "paid_shipping", "cancelled_by_user") or doc["pay_status"] != "unpaid":
            return "not_required", "订单无需恢复"
        if state not in ("suspended", "cancelled_by_risk") or doc["pre_risk_status"] != "created":
            return "failed", "订单原始状态异常"
        docs.switch_order_status(conn, doc["id"], doc["pre_risk_status"])
    elif kind == "coupon":
        if state == "used":
            return "not_required", "券已核销"
        if state == "expired" or doc["expire_at"] <= _now():
            return "failed", "券已过期"
        if state == "valid":
            return "not_required", "券已有效"
        docs.update_coupon_status(conn, doc["id"], "valid")
    else:
        if state in ("withdrawn_by_user", "refund_completed", "pending_process"):
            return "not_required", "售后申请无需恢复"
        docs.update_after_sale_status(conn, doc["id"], "pending_process")
    return "recovered", None


def _block(conn, kind, number):
    if kind == "login":
        return
    doc = _document(conn, kind, number)
    if not doc:
        raise BizError(30002)
    state = doc["status"]
    if kind == "order":
        if state in ("cancelled_by_risk", "completed", "paid_shipping", "cancelled_by_user", "closed_timeout") or doc["pay_status"] != "unpaid":
            logging.getLogger("risk").info("stage=reject_order doc_id=%s preserved_status=%s", doc["id"], state)
            return
        changed = (docs.cancel_reviewed_order(conn, doc["id"]) if state == "suspended" else
                   docs.switch_order_status(conn, doc["id"], "cancelled_by_risk", set_pre_risk=True))
        if not changed and _document(conn, kind, number)["status"] != "cancelled_by_risk":
            raise BizError(30002)
    elif kind == "coupon" and state in ("suspended", "valid"):
        docs.update_coupon_status(conn, doc["id"], "invalid_by_risk")
    elif kind == "after_sale" and state in ("suspended", "pending_process"):
        docs.update_after_sale_status(conn, doc["id"], "rejected_by_risk")


def _targets(payload):
    raw = payload["blacklist_targets"]
    if (payload["conclusion"] == "manual_reject_blacklist") != bool(raw) or len(raw) > 20:
        raise BizError(10001)
    if any(t["dimension"] not in LIST_DIMENSIONS for t in raw):
        raise BizError(10002)
    return [dict(dimension=d, value=v) for d, v in sorted({(t["dimension"], t["value"]) for t in raw})]


def _add_blacklist(conn, row, targets, reason, user):
    buyer = subject_repo.buyer_profile(conn, row["buyer_id"])
    graph = _graph(conn, row["buyer_id"], buyer["buyer_no"])
    visible = {("user" if n["node_type"] == "buyer" else n["node_type"], n["value"]) for n in graph["nodes"]}
    if any((t["dimension"], t["value"]) not in visible for t in targets):
        raise BizError(10001, "仅能选择主账号或图谱内可见主体")
    result = dict(added=[], reactivated=[], skipped_already_active=[])
    for target in targets:
        dim, value = target["dimension"], target["value"]
        entry = list_repo.find_list_entry_for_update(conn, dim, value, "black")
        if not entry:
            eid = list_repo.insert_list_entry(conn, "black", dim, value, reason, None, user.id)
            result["added"].append(dict(target, id=eid, list_type="black"))
        elif _active_black(entry):
            result["skipped_already_active"].append(target)
        else:
            list_repo.reactivate_list_entry(conn, entry["id"], reason, None, user.id)
            result["reactivated"].append(dict(target, id=entry["id"], list_type="black"))
    return result


def _active_black(entry):
    return (entry and entry["list_type"] == "black" and entry["status"] == "active"
            and (entry["expire_at"] is None or entry["expire_at"] > _now()))


def _resolve(conn, row, conclusion):
    repo.resolve(conn, row["id"], conclusion)
    events = event_repo.lock_case_events(conn, row["id"])
    event_repo.update_case_events(conn, row["id"], conclusion == "manual_pass")
    result = _status(conn, row["case_no"], "original_conclusion", "final_conclusion", "closed_at")
    return events, dict(result, idempotent_replay=False)


def dispose_case(case_no, payload, current_user, request_id):
    conclusion, reason = payload["conclusion"], _reason(payload)
    if conclusion not in ("manual_pass", "manual_reject", "manual_reject_blacklist"):
        raise BizError(10002)
    targets = _targets(payload)
    with write_transaction() as conn:
        row = _lock(conn, case_no, payload["round_no"])
        if row["source"] != "system_review" or row["current_round"] != 1:
            raise BizError(30003)
        old = repo.find_case_action(conn, row["id"], 1, "manual_dispose")
        if old:
            if old["conclusion"] != conclusion or json.loads(old["blacklist_targets"] or "[]") != targets:
                raise BizError(40004)
            return dict(json.loads(old["after_state"]), idempotent_replay=True)
        _owner(row, current_user)
        events, result = _resolve(conn, row, conclusion)
        passed = conclusion == "manual_pass"
        result.update(biz_restore=[] if passed else None, blacklist=None)
        for (kind, number), event in _objects(events).items():
            if passed:
                outcome, message = _recover_one_item(conn, row["id"], kind, number, event["id"])
                result["biz_restore"].append(dict(object_type=kind, object_no=number, result=outcome, reason=message))
            else:
                _block(conn, kind, number)
        if targets:
            result["blacklist"] = _add_blacklist(conn, row, targets, reason, current_user)
        _record(conn, row, current_user, request_id, "manual_dispose", reason, result, conclusion, targets)
        return result


def reopen_case(case_no, payload, current_user, request_id):
    reason = _reason(payload)
    with write_transaction() as conn:
        row = _lock(conn, case_no, payload["round_no"])
        if row["status"] != "resolved":
            raise BizError(30002)
        if row["source"] != "system_auto_reject" or row["final_conclusion"] not in ("auto_reject", "manual_reject"):
            raise BizError(30003)
        repo.reopen(conn, row["id"], current_user.id, reason)
        result = _status(conn, case_no, "last_reopen_by", "last_reopen_by_name", "last_reopen_reason", "last_reopened_at")
        _record(conn, row, current_user, request_id, "reopen", reason, result)
        return result


def _candidate_blacklist_entries(conn, row, events):
    buyer = subject_repo.buyer_profile(conn, row["buyer_id"])
    subjects = {("user", buyer["buyer_no"])}
    for e in events:
        device = subject_repo.device_number(conn, e["device_id"])
        subjects.add(("device", device))
        subjects.update((k, e[k]) for k in ("phone", "ip", "address") if e[k])
    return [dict(_view(item), decision=None) for item in list_repo.lock_black_candidates(conn, subjects)]


def _resume_recovery_if_needed(action_id, row, user, request_id):
    # 持久化一项后即提交。重入时先锁批次，仅接手尚无结果的明细。
    while True:
        item = None
        try:
            with transaction() as conn:
                batch = repo.find_recovery_batch_for_update(conn, action_id)
                if batch["finished_at"]:
                    return
                item = repo.next_recovery_item(conn, batch["id"])
                if not item:
                    _finalize_recovery_batch(conn, batch, row, user, request_id)
                    return
                outcome, message = _recover_one_item(conn, row["id"], item["object_type"], item["object_no"],
                                                     item["event_id"])
                repo.update_recovery_item(conn, item["id"], outcome, message)
        except (TimeoutError, pymysql.MySQLError) as exc:
            timeout = (isinstance(exc, TimeoutError) or exc.args[:1] in ((1205,), (3024,))
                       or "timed out" in str(exc).lower())
            if not item or not timeout:
                raise BizError(50002) from None
            # 回执丢失时原事务可能已提交。新事务重新锁批次，绝不覆盖已落库的结果。
            with write_transaction() as conn:
                batch = repo.find_recovery_batch_for_update(conn, action_id)
                if batch["finished_at"]:
                    return
                missing = repo.next_recovery_item(conn, batch["id"])
                if missing and missing["id"] == item["id"]:
                    repo.update_recovery_item(conn, item["id"], "failed", "业务联动超时")


def _finalize_recovery_batch(conn, batch, row, user, request_id):
    details = _recovery(conn, row["id"])
    counts = Counter(i["result"] for i in details["items"])
    if len(details["items"]) != batch["total_count"] or counts[None]:
        raise BizError(50001)
    if repo.finish_recovery(conn, batch["id"], counts):
        audit_service.append_audit(conn, "biz_recover", user, "case", row["case_no"], None,
                                   _recovery(conn, row["id"]), None, request_id)


def reverse_case(case_no, payload, current_user, request_id):
    conclusion, reason = payload["conclusion"], _reason(payload)
    if conclusion not in ("manual_pass", "manual_reject"):
        raise BizError(10002)
    passed = conclusion == "manual_pass"
    with write_transaction() as conn:
        row = _lock(conn, case_no, payload["round_no"])
        if row["source"] != "system_auto_reject" or row["current_round"] < 2:
            raise BizError(30003)
        if row["last_reopen_by"] == current_user.id:
            raise BizError(30008)
        old = repo.find_case_action(conn, row["id"], row["current_round"], "reverse")
        if old:
            if old["conclusion"] != conclusion:
                raise BizError(40004)
            action_id = old["id"]
            result = dict(json.loads(old["after_state"]), idempotent_replay=True)
        else:
            _owner(row, current_user)
            events, result = _resolve(conn, row, conclusion)
            candidates = _candidate_blacklist_entries(conn, row, events) if passed else None
            action_id = _record(conn, row, current_user, request_id, "reverse", reason, result,
                                conclusion, candidates=candidates)
            if passed:
                repo.create_recovery_batch(conn, "REC" + secrets.token_hex(12), row["id"], action_id,
                                           current_user.id, _objects(events))
    if passed:
        _resume_recovery_if_needed(action_id, row, current_user, request_id)
        with read_connection() as conn:
            conn.begin()
            return dict(result, recovery_batch=_recovery(conn, row["id"]), blacklist_confirm=_confirmation(conn, row["id"]))
    return dict(result, recovery_batch=None, blacklist_confirm=None)


def confirm_blacklist(case_no, payload, current_user, request_id):
    action_id = payload["confirm_batch_id"]
    decisions = {i["list_entry_id"]: i["decision"] for i in payload["items"]}
    if not decisions or len(decisions) != len(payload["items"]) or set(decisions.values()) - {"remove", "keep"}:
        raise BizError(10001)
    with write_transaction() as conn:
        row = _lock(conn, case_no)
        action = repo.find_action_by_id_for_update(conn, action_id)
        if (not action or action["case_id"] != row["id"] or action["action_type"] != "reverse"
                or action["blacklist_confirm_status"] != "pending"):
            raise BizError(30004)
        candidates = json.loads(action["blacklist_confirm_result"])
        if {i["list_entry_id"] for i in candidates} != decisions.keys():
            raise BizError(10001)
        removed, kept, snapshots = [], [], []
        reason = "改判放行确认移出（案件 " + row["case_no"] + "）"
        for entry in sorted(candidates, key=lambda e: e["list_entry_id"]):
            eid = entry["list_entry_id"]
            current = list_repo.get_list_entry_by_id_for_update(conn, eid)
            item = _pick(entry, "list_entry_id", "dimension", "value", "list_type")
            entry.update(decision=decisions[eid], confirmed_by=current_user.id, confirmed_at=to_bj_str(_now()),
                         status_at_confirm=current["status"] if current else None)
            if decisions[eid] == "keep":
                kept.append(item)
                continue
            if not _active_black(current) or any(current[k] != entry[k] for k in ("dimension", "value")):
                raise BizError(40005)
            list_repo.remove_list_entry(conn, eid, current_user.id, reason)
            snapshots.append(entry)
            removed.append(dict(item, removed_at=to_bj_str(list_repo.get_list_entry_by_id_for_update(conn, eid)["removed_at"])))
        repo.update_blacklist_confirm(conn, action_id, json.dumps(candidates), current_user.id)
        confirmed = _confirmation(conn, row["id"])
        if removed:
            audit_service.append_audit(conn, "blacklist_remove", current_user, "case", row["case_no"], None,
                                       dict(confirm_batch_id=action_id, removed=snapshots), reason, request_id)
        return dict(case_no=row["case_no"], confirm_batch_id=action_id, blacklist_confirm_status="confirmed",
                    blacklist_confirmed_at=confirmed["blacklist_confirmed_at"], removed=removed, kept=kept)


def archive_case(case_no, payload, current_user, request_id):
    reason = (payload.get("reason") or "").strip() or "审核员确认手动归档"
    with write_transaction() as conn:
        row = _lock(conn, case_no, payload["round_no"], archive=True)
        if row["status"] == "archived":
            old = repo.find_case_action(conn, row["id"], row["current_round"], "archive")
            if old and old["user_id"] == current_user.id:
                return dict(json.loads(old["after_state"]), idempotent_replay=True)
            raise BizError(30007)
        if row["status"] != "resolved":
            raise BizError(30002)
        if repo.find_confirmation(conn, row["id"], True):
            raise BizError(30005)
        if repo.has_unfinished_recovery_batch(conn, row["id"]):
            raise BizError(30006)
        repo.archive(conn, row["id"], current_user.id)
        result = _status(conn, case_no, "archived_at", "archived_by_name")
        result.update(archived_by=current_user.id, idempotent_replay=False)
        _record(conn, row, current_user, request_id, "archive", reason, result)
        return result
