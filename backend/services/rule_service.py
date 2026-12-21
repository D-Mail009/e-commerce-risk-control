import json

from pymysql import IntegrityError

from core.database import read_connection, write_transaction
from core.exceptions import BizError
from core.response import page_result, to_bj_str
from domain.ast_validator import validate_rule_payload
from domain.enums import EVENT_TYPES, VERIFY_METHODS
from repositories import rule_repo as repo
from services.audit_service import append_audit


def _rule(row, detail=False):
    if not row:
        raise BizError(30301)
    data = {k: row[k] for k in ("rule_code", "rule_name", "score", "event_type", "version", "created_by", "updated_by")}
    data.update(rule_id=row["id"], enabled=bool(row["enabled"]), created_at=to_bj_str(row["created_at"]),
                updated_at=to_bj_str(row["updated_at"]))
    if detail:
        data["conditions"] = json.loads(row["conditions_json"])
    return data


def list_rules(filters, page, page_size):
    if filters.get("event_type") not in (None, "all", *EVENT_TYPES) or filters.get("enabled") not in (None, 0, 1):
        raise BizError(10002)
    with read_connection() as conn:
        rows, total = repo.list_all_rules(conn, filters, page, page_size)
    return page_result([_rule(r) for r in rows], total, page, page_size)


def get_rule(rule_id):
    with read_connection() as conn:
        return _rule(repo.get_rule_by_id(conn, rule_id), True)


def _validate(payload):
    if payload["verify_method"] not in VERIFY_METHODS or payload.get("event_type", "all") not in ("all", *EVENT_TYPES):
        raise BizError(10002)
    if not 5 <= len(payload["change_reason"].strip()) <= 200:
        raise BizError(10001, "变更原因须为 5~200 字")
    if "enabled" in payload and type(payload["enabled"]) is not bool:
        raise BizError(10002)
    if "conditions" in payload:
        errors = validate_rule_payload(payload.get("rule_code"), payload["rule_name"], payload["event_type"],
            payload["score"], payload["conditions"], payload["change_reason"], payload["verify_method"],
            "rule_code" in payload)
        if errors:
            raise BizError(10001 if errors[0].startswith(("规则编码", "规则名称")) else 10003, errors[0])


def _conflict(row, payload):
    raise BizError(40006, data={"your_version": payload["version"], "latest_version": row["version"]})


def _save(conn, rule_id, change, payload, user, request_id, before=None):
    row = repo.get_rule_for_update(conn, rule_id)
    reason, method = payload["change_reason"], payload["verify_method"]
    repo.insert_rule_version(conn, row, change, reason, method, user.id, user.username)
    after = dict(_rule(row, True), change_type=change, change_reason=reason, verify_method=method)
    append_audit(conn, "rule_change", user, "rule", row["rule_code"], before, after, reason, request_id)
    return _rule(row)


def create_rule(payload, current_user, request_id):
    _validate(payload)
    with write_transaction() as conn:
        try:
            rule_id = repo.insert_rule(conn, payload["rule_code"], payload["rule_name"], payload["event_type"],
                                      json.dumps(payload["conditions"]), payload["score"], current_user.id)
        except IntegrityError as exc:
            if exc.args[0] == 1062:
                raise BizError(20006) from None
            raise
        return _save(conn, rule_id, "create", payload, current_user, request_id)


def update_rule(rule_id, payload, current_user, request_id):
    _validate(payload)
    with write_transaction() as conn:
        before = _rule(repo.get_rule_for_update(conn, rule_id), True)
        if before["version"] != payload["version"] or not repo.update_rule(
                conn, rule_id, payload["version"], payload["rule_name"], payload["event_type"],
                json.dumps(payload["conditions"]), payload["score"], current_user.id):
            _conflict(before, payload)
        return _save(conn, rule_id, "edit", payload, current_user, request_id, before)


def toggle_rule(rule_id, payload, current_user, request_id):
    _validate(payload)
    with write_transaction() as conn:
        row = repo.get_rule_for_update(conn, rule_id)
        before = _rule(row, True)
        if before["enabled"] == payload["enabled"]:
            return dict(_rule(row), idempotent_replay=True)
        repo.toggle_rule(conn, rule_id, payload["enabled"], current_user.id)
        result = _save(conn, rule_id, "toggle", payload, current_user, request_id, before)
        return dict(result, idempotent_replay=False)


def list_rule_versions(rule_id, page, page_size):
    with read_connection() as conn:
        if not repo.get_rule_by_id(conn, rule_id):
            raise BizError(30301)
        rows, total = repo.list_rule_versions(conn, rule_id, page, page_size)
    items = []
    for r in rows:
        item = {k: r[k] for k in ("rule_id", "rule_code", "rule_name", "event_type", "version",
                                  "change_type", "score", "change_reason", "verify_method", "user_id")}
        items.append(dict(item, version_id=r["id"], enabled=bool(r["enabled"]), username=r["username_snapshot"],
                          conditions=json.loads(r["conditions_json"]), created_at=to_bj_str(r["created_at"])))
    return page_result(items, total, page, page_size)


def _threshold(row):
    if not row:
        raise BizError(50001)
    return {**{k: v for k, v in row.items() if k != "id"}, "updated_at": to_bj_str(row["updated_at"])}


def get_thresholds():
    with read_connection() as conn:
        return _threshold(repo.get_thresholds(conn))


def update_thresholds(payload, current_user, request_id):
    _validate(payload)
    if not 0 < payload["review_threshold"] < payload["reject_threshold"] < 100:
        raise BizError(10003)
    with write_transaction() as conn:
        before = _threshold(repo.get_thresholds_for_update(conn))
        if before["version"] != payload["version"]:
            _conflict(before, payload)
        baseline = repo.count_pending_cases(conn)
        if not repo.update_thresholds(conn, payload, baseline, current_user.id):
            _conflict(before, payload)
        after = _threshold(repo.get_thresholds(conn))
        append_audit(conn, "threshold_change", current_user, "threshold", "1", before, after,
                     payload["change_reason"], request_id)
        return after
