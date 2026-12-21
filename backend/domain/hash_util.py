import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

GENESIS_HASH = "0" * 64
REQUEST_HASH_FIELDS = (
    "address", "after_sale_no", "amount", "category", "coupon_code", "coupon_name",
    "coupon_record_no", "device_id", "event_time", "event_type", "expire_at", "face_value",
    "ip", "login_channel", "order_no", "pay_method", "phone", "product_name", "refund_amount",
    "refund_reason", "user_id",
)
AUDIT_HASH_FIELDS = (
    "action_type", "after_json", "before_json", "chain_seq", "created_at", "object_id",
    "object_type", "prev_hash", "reason", "request_id", "user_id", "username_snapshot",
)


def canonical_request_payload(event: dict) -> dict:
    data = {k: event.get(k) for k in REQUEST_HASH_FIELDS}
    data["phone"] = data["phone"] or event.get("shipping_phone")
    data["address"] = data["address"] or event.get("shipping_address")
    if data["amount"] is None:
        data["amount"] = event.get("pay_amount")
    for key, value in data.items():
        if value == "":
            data[key] = None
        elif value is not None and key in ("amount", "face_value", "refund_amount"):
            data[key] = str(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
        elif value is not None and key in ("event_time", "expire_at"):
            data[key] = value.strip()
    return data


def canonical_audit_payload(record: dict) -> dict:
    data = {k: record.get(k) for k in AUDIT_HASH_FIELDS}
    dt = data["created_at"]
    if isinstance(dt, datetime):
        if dt.tzinfo:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        data["created_at"] = dt.isoformat(" ", timespec="milliseconds")
    return data


def _digest(prefix: str, payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256((prefix + body).encode("utf-8")).hexdigest()


def calc_request_hash(event: dict) -> str:
    return _digest("", canonical_request_payload(event))


def calc_audit_record_hash(prev_hash: str, record: dict) -> str:
    return _digest(prev_hash, canonical_audit_payload({**record, "prev_hash": prev_hash}))
