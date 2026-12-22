import csv
import io
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from pymysql import IntegrityError, MySQLError, OperationalError

from core.config import GREY_DEFAULT_DAYS
from core.database import read_connection, transaction, write_transaction
from core.exceptions import BizError
from core.response import BJ_TZ, page_result, parse_expire_at_bj, to_bj_str
from domain.enums import LIST_DIMENSIONS, LIST_TYPES, LIST_EFFECTIVE_STATUSES
from repositories import list_repo as repo
from services.audit_service import append_audit

MAX_BYTES = 2 * 1024 * 1024
_HEADER = ["名单类型", "维度", "值", "原因", "到期日"]
_COLORS = dict(zip(("黑名单", "白名单", "灰名单"), LIST_TYPES, strict=True))
_DIMS = dict(zip(("账号", "手机号", "IP", "设备", "地址"), LIST_DIMENSIONS, strict=True))


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _active(row, now):
    return row["status"] == "active" and (row["expire_at"] is None or row["expire_at"] > now)


def _view(row):
    fields = ("id", "list_type", "dimension", "value", "reason", "effective_status", "created_by",
              "created_by_name", "removed_by", "removed_by_name", "remove_reason")
    return {**{k: row[k] for k in fields},
            **{k: to_bj_str(row[k]) for k in ("expire_at", "created_at", "removed_at")}}


def list_entries(filters, page, page_size):
    for key, allowed in (("list_type", LIST_TYPES), ("dimension", LIST_DIMENSIONS),
                         ("effective_status", LIST_EFFECTIVE_STATUSES)):
        if filters.get(key) and filters[key] not in allowed:
            raise BizError(10002)
    with read_connection() as conn:
        rows, total = repo.list_entries(conn, filters, page, page_size, _now())
    return page_result([_view(r) for r in rows], total, page, page_size)


def _valid_value(dim, value):
    if dim in ("user", "device"):
        return bool(re.fullmatch("[A-Z0-9-]+", value)) and len(value) <= (32 if dim == "user" else 64)
    if dim == "phone":
        return bool(re.fullmatch("[0-9]{11}", value))
    if dim == "ip":
        try:
            IPv4Address(value)
            return True
        except ValueError:
            return False
    return 2 <= len(value.strip()) <= 255


def _errors(data):
    dim = data["dimension"]
    if data["list_type"] not in LIST_TYPES:
        yield "list_type", "名单类型", "名单类型非法", 10002
    if dim not in LIST_DIMENSIONS:
        yield "dimension", "维度", "维度取值非法", 10002
    elif not _valid_value(dim, data["value"]):
        yield "value", "主体值", "主体值格式非法", 10001
    if not 2 <= len(data["reason"].strip()) <= 200:
        yield "reason", "原因", "原因须为 2~200 字", 10001


def _expiry(data, now):
    value = parse_expire_at_bj(data.get("expire_at"))
    if value is None and data["list_type"] == "grey":
        today = now.replace(tzinfo=timezone.utc).astimezone(BJ_TZ).date()
        return parse_expire_at_bj((today + timedelta(days=GREY_DEFAULT_DAYS)).isoformat())
    return value


def _key(data):
    return data["dimension"], data["value"], data["list_type"]


def _store(conn, data, existing, user_id):
    if existing:
        repo.reactivate_list_entry(conn, existing["id"], data["reason"], data["expire_at"], user_id)
        return existing["id"]
    return repo.insert_list_entry(conn, data["list_type"], data["dimension"], data["value"],
                                  data["reason"], data["expire_at"], user_id)


def _write(action):
    # 两个事务同时锁定缺失键时可能发生间隙锁死锁，重新读取一次真实状态。
    for attempt in range(2):
        try:
            with transaction() as conn:
                return action(conn)
        except (IntegrityError, OperationalError) as exc:
            if exc.args[0] in (1213, 1062) and attempt == 0:
                continue
            raise BizError(50002) from None
        except MySQLError:
            raise BizError(50002) from None


def create_entry(payload, current_user, request_id):
    for _, _, message, code in _errors(payload):
        raise BizError(code, message)

    def create(conn):
        row = repo.find_list_entry_for_update(conn, *_key(payload))
        now = _now()
        if row and _active(row, now):
            raise BizError(20004)
        data = dict(payload, expire_at=_expiry(payload, now))
        entry_id = _store(conn, data, row, current_user.id)
        return dict(list_entry=_view(repo.get_entry_view(conn, entry_id, now)), reactivated=bool(row))

    return _write(create)


def _change(entry_id, reason, current_user, request_id, remove, expire_at=None):
    if not 2 <= len(reason.strip()) <= 200:
        raise BizError(10001)
    with write_transaction() as conn:
        row = repo.get_list_entry_by_id_for_update(conn, entry_id)
        now = _now()
        if not row:
            raise BizError(30301)
        if not _active(row, now):
            raise BizError(30009)
        if remove:
            repo.remove_list_entry(conn, entry_id, current_user.id, reason)
        else:
            repo.update_list_entry(conn, entry_id, reason, parse_expire_at_bj(expire_at))
        after = _view(repo.get_entry_view(conn, entry_id, now))
        if remove and row["list_type"] == "black":
            append_audit(conn, "blacklist_remove", current_user, "list_entry", entry_id, row, after, reason, request_id)
        return after


def update_entry(entry_id, payload, current_user, request_id):
    return _change(entry_id, payload["reason"], current_user, request_id, False, payload.get("expire_at"))


def remove_entry(entry_id, payload, current_user, request_id):
    return _change(entry_id, payload["remove_reason"], current_user, request_id, True)


def download_template():
    return (",".join(_HEADER) + "\r\n黑名单,设备,DEV-BLK-002,批量导入已知黑产设备,\r\n").encode("utf-8-sig")


def _parse(content, filename):
    suffix = Path(filename).suffix.lower()
    if suffix not in (".csv", ".xlsx") or not 0 < len(content) <= MAX_BYTES:
        raise BizError(10001, "仅接受不超过 2 MB 的 CSV 或 XLSX")
    workbook = None
    rows = []
    try:
        if suffix == ".csv":
            source = csv.reader(io.StringIO(content.decode("utf-8-sig")), strict=True)
        else:
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(m.file_size for m in archive.infolist()) > 64 * 1024 * 1024:
                    raise BizError(10001, "工作簿展开后过大")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
            source = workbook.active.iter_rows(values_only=True)
        for no, raw in enumerate(source, 1):
            if len(raw) != 5:
                raise BizError(10001, "文件每行须有 5 列")
            values = [v.date().isoformat() if isinstance(v, datetime) and v.time() == datetime.min.time()
                      else str(v if v is not None else "").strip() for v in raw]
            if no == 1 and values == _HEADER:
                continue
            if len(rows) >= 1000:
                raise BizError(10001, "数据行不得超过 1000")
            color, dim, value, reason, expiry = values
            rows.append(dict(no=no, list_type=_COLORS.get(color, color), dimension=_DIMS.get(dim, dim),
                             value=value, reason=reason, expire_at=expiry))
    except BizError:
        raise
    except Exception:
        raise BizError(10001, "文件解析失败") from None
    finally:
        if workbook:
            workbook.close()
    if not rows:
        raise BizError(10001, "文件缺少数据行")
    return rows


def import_entries(file_bytes, filename, current_user, request_id):
    rows = _parse(file_bytes, filename)
    # 同库表的大小写不敏感唯一索引保持一致，错误行仍回显文件原值。
    def comparison_key(row):
        return row["dimension"], row["value"].casefold(), row["list_type"]

    counts = Counter(comparison_key(r) for r in rows)
    now = _now()
    errors, valid = [], []
    for row in rows:
        issues = list(_errors(row))
        if counts[comparison_key(row)] > 1:
            issues.append(("value", "主体值", "同文件内重复（同维度同值同类型）", 20005))
        try:
            row["expire_at"] = _expiry(row, now)
        except BizError:
            issues.append(("expire_at", "到期日", "到期日格式非法", 20005))
        for field, column, message, _ in issues:
            errors.append(dict(row_no=row["no"], column=column, message=message, raw_value=row[field]))
        if not issues:
            valid.append(row)

    def save(conn):
        locked = repo.list_entries_for_import_check(conn, [_key(row) for row in valid])
        problems = errors.copy()
        for row in valid:
            old = locked[_key(row)]
            if old and _active(old, now):
                problems.append(dict(row_no=row["no"], column="主体值", message="已存在生效名单", raw_value=row["value"]))
        result = dict(total_rows=len(rows), inserted_count=0, reactivated_count=0, imported_count=0,
                      errors=sorted(problems, key=lambda e: e["row_no"]))
        if problems:
            raise BizError(20005, data=result)
        changes = []
        for row in sorted(valid, key=_key):
            old = locked[_key(row)]
            entry_id = _store(conn, row, old, current_user.id)
            if old:
                changes.append(dict(before=old, after=repo.get_entry_view(conn, entry_id, now)))
        result.update(inserted_count=len(rows) - len(changes), reactivated_count=len(changes), imported_count=len(rows))
        append_audit(conn, "list_import", current_user, "list_import_batch", "IMP-" + secrets.token_hex(12),
                     None, dict(result, reactivated=changes), "批量导入名单", request_id)
        return result

    return _write(save)
