import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from core.exceptions import BizError

BJ_TZ = timezone(timedelta(hours=8))
UTC_TZ = timezone.utc
DATETIME_FMT = "%Y-%m-%d %H:%M:%S"
DATE_FMT = "%Y-%m-%d"
DataT = TypeVar("DataT")


class SuccessResponse(BaseModel, Generic[DataT]):
    code: int
    message: str
    data: DataT
    request_id: str


def generate_request_id() -> str:
    return f"req_{datetime.now(BJ_TZ):%Y%m%d%H%M%S}_{secrets.token_hex(3)}"


def ok(data: Any = None, request_id: str = "") -> dict:
    return {"code": 0, "message": "ok", "data": data, "request_id": request_id}


def fail(code: int, message: str, request_id: str = "", data: Any = None) -> dict:
    return {"code": code, "message": message, "data": data, "request_id": request_id}


def page_result(items: list[dict], total: int, page: int, page_size: int) -> dict:
    return {"list": items, "total": int(total), "page": int(page), "page_size": int(page_size)}


def to_bj_str(dt_utc: datetime | None) -> str | None:
    if dt_utc is None:
        return None
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=UTC_TZ)
    return dt_utc.astimezone(BJ_TZ).strftime(DATETIME_FMT)


def from_bj_str(s: str) -> datetime:
    try:
        value = s.strip()
        local = datetime.strptime(value, DATETIME_FMT)
        if local.strftime(DATETIME_FMT) != value:
            raise ValueError
        return local.replace(tzinfo=BJ_TZ).astimezone(UTC_TZ).replace(tzinfo=None)
    except (ValueError, OverflowError, AttributeError):
        raise BizError(10001, "时间格式必须为 YYYY-MM-DD HH:mm:ss") from None


def parse_expire_at_bj(s: str | None) -> datetime | None:
    if not s or not s.strip():
        return None
    value = s.strip()
    if len(value) == 10:
        value += " 23:59:59"
    return from_bj_str(value).replace(microsecond=999000)


def fmt_money(v: Decimal | int | float | str | None) -> str:
    try:
        amount = Decimal(str(v)) if v is not None else Decimal(0)
        if not amount.is_finite():
            raise InvalidOperation
        return str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        raise BizError(10001, "金额格式非法") from None


def mask_phone(p: str | None) -> str:
    if not p:
        return ""
    if len(p) >= 7:
        return p[:3] + "****" + p[-4:]
    return p[0] + "****" + p[-1] if len(p) > 2 else "****"
