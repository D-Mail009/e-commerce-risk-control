import json
import re
from datetime import datetime, timezone
from decimal import Decimal

from core.database import read_connection
from core.exceptions import BizError
from core.response import from_bj_str, mask_phone, page_result, to_bj_str
from domain.enums import AUDIT_ACTION_TYPES, AUDIT_OBJECT_TYPES
from domain.hash_util import GENESIS_HASH, calc_audit_record_hash
from repositories import audit_repo

_ACTIONS = dict(zip(AUDIT_ACTION_TYPES, (
    "重开复核", "复核处置", "业务恢复", "黑名单移出", "手动归档", "规则变更",
    "阈值调整", "人工处置", "名单导入",
), strict=True))


def _safe(value, key=""):
    if value is None:
        return None
    if key in ("password", "password_hash", "authorization", "token", "access_token", "jwt", "token_version"):
        return "***"
    if isinstance(value, dict):
        return {k: _safe(v, str(value.get("dimension") if k == "value" else k).lower())
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    if key in ("address", "shipping_address"):
        return "***"
    if key in ("phone", "shipping_phone"):
        return mask_phone(str(value))
    if isinstance(value, str):
        value = re.sub(r"(?i)\bBearer\s+\S+", "Bearer ***", value)
        value = re.sub(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+", "***", value)
        value = re.sub(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}", "***", value)
        return re.sub(r"(?<!\d)1\d{10}(?!\d)", lambda m: mask_phone(m[0]), value)
    if isinstance(value, datetime):
        return to_bj_str(value)
    if isinstance(value, Decimal):
        return format(value, ".2f")
    return value


def append_audit(conn, action_type, user, object_type, object_id, before, after, reason, request_id):
    if action_type not in AUDIT_ACTION_TYPES or object_type not in AUDIT_OBJECT_TYPES:
        raise ValueError("非法审计类型")
    head = audit_repo.lock_audit_head(conn)
    if not head:
        raise BizError(50001)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = dict(chain_seq=head["last_seq"] + 1, prev_hash=head["last_hash"], action_type=action_type,
               user_id=user.id, username_snapshot=user.username, object_type=object_type,
               object_id=str(object_id), before_json=_safe(before), after_json=_safe(after),
               reason=_safe(reason), request_id=request_id,
               created_at=now.replace(microsecond=now.microsecond // 1000 * 1000))
    row["record_hash"] = calc_audit_record_hash(head["last_hash"], row)
    for key in ("before_json", "after_json"):
        if row[key] is not None:
            row[key] = json.dumps(row[key], ensure_ascii=False)
    audit_id = audit_repo.insert_audit_log(conn, row)
    if audit_repo.update_audit_head(conn, row["chain_seq"], row["record_hash"]) != 1:
        raise BizError(50001)
    return audit_id


def _decode(row):
    for key in ("before_json", "after_json"):
        if isinstance(row[key], str):
            try:
                row[key] = json.loads(row[key])
            except json.JSONDecodeError:
                pass
    return row


def _item(row, detail=False):
    _decode(row)
    item = {key: row[key] for key in ("chain_seq", "action_type", "user_id", "object_type",
                                      "object_id", "reason", "request_id")}
    summary = _ACTIONS[row["action_type"]]
    after = row["after_json"]
    if isinstance(after, dict):
        if row["action_type"] == "reverse":
            summary = {"manual_pass": "改判放行", "manual_reject": "维持拦截"}.get(after.get("final_conclusion"), summary)
        elif "version" in after:
            summary += " · 版本 " + str(after["version"])
        elif "imported_count" in after:
            summary += " " + str(after["imported_count"]) + " 条"
        elif "final_conclusion" in after:
            summary += " · " + str(after["final_conclusion"])
    item.update(audit_id=row["id"], username=row["username_snapshot"], summary=summary,
                created_at=to_bj_str(row["created_at"]))
    if detail:
        item.update({k: row[k] for k in ("prev_hash", "record_hash", "before_json", "after_json")})
    return item


def _page(query, args, page, page_size):
    if page < 1 or not 1 <= page_size <= 100:
        raise BizError(10001)
    with read_connection() as conn:
        rows, total = query(conn, *args, page, page_size)
    return page_result([_item(r) for r in rows], total, page, page_size)


def list_audit_logs(filters, page, page_size):
    filters = dict(filters)
    if filters.get("action_type") and filters["action_type"] not in AUDIT_ACTION_TYPES:
        raise BizError(10002)
    if any(len(filters.get(k) or "") > 64 for k in ("operator", "object_id")):
        raise BizError(10001)
    for k in ("start_time", "end_time"):
        if filters.get(k):
            filters[k] = from_bj_str(filters[k])
    if filters.get("end_time"):
        filters["end_time"] = filters["end_time"].replace(microsecond=999000)
        if filters.get("start_time") and filters["start_time"] > filters["end_time"]:
            raise BizError(10001)
    return _page(audit_repo.list_audit_logs, (filters,), page, page_size)


def list_object_audit(object_type, object_id, page, page_size):
    if object_type not in ("case", "rule", "list_entry", "threshold") or not object_id:
        raise BizError(10001)
    return _page(audit_repo.list_audit_by_object, (object_type, object_id), page, page_size)


def get_audit_log(audit_id):
    if audit_id < 1:
        raise BizError(10001)
    with read_connection() as conn:
        row = audit_repo.get_audit_log(conn, audit_id)
    if not row:
        raise BizError(30301)
    return _item(row, True)


def verify_chain():
    with read_connection() as conn:
        conn.begin()
        head = audit_repo.get_audit_head(conn)
        if not head:
            raise BizError(30301)
        seq, prev = 0, GENESIS_HASH

        def result(bad=None, message="哈希链连续完整"):
            return dict(valid=bad is None, checked_count=seq, head_seq=head["last_seq"],
                        last_hash=head["last_hash"], first_bad_seq=bad, message=message)

        while rows := audit_repo.iter_audit_chain(conn, seq, 500):
            for row in rows:
                if row["chain_seq"] != seq + 1 or seq >= head["last_seq"]:
                    return result(seq + 1, "审计序号不连续或超出链头")
                if row["prev_hash"] != prev:
                    return result(seq + 1, "前序摘要不匹配")
                if calc_audit_record_hash(prev, _decode(row)) != row["record_hash"]:
                    return result(seq + 1, "记录摘要不匹配")
                seq, prev = row["chain_seq"], row["record_hash"]
        if seq != head["last_seq"]:
            return result(seq + 1, "审计记录缺失")
        if prev != head["last_hash"]:
            return result(max(seq, 1), "链头摘要不匹配")
        return result()
