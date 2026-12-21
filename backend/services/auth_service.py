from contextlib import closing
from typing import TYPE_CHECKING, Any

from pymysql import MySQLError

from core.database import get_connection, transaction
from core.exceptions import BizError
from core.security import create_access_token, verify_password
from repositories import user_repo

if TYPE_CHECKING:
    from api.deps import CurrentUser


def _find_user(username: str) -> dict | None:
    try:
        with closing(get_connection()) as conn:
            return user_repo.find_by_username(conn, username)
    except MySQLError:
        raise BizError(50002) from None


def login(username: str, password: str) -> dict[str, Any]:
    username = (username or "").strip()
    if not username or not password:
        raise BizError(10001)
    row = _find_user(username)
    if not row or not verify_password(password, row["password_hash"]):
        raise BizError(30104)
    if row["status"] != "active":
        raise BizError(30103)
    token, expires_in = create_access_token(row["username"], row["token_version"])
    return {
        "token": token, "token_type": "Bearer", "expires_in": expires_in,
        "user": {
            "user_id": row["id"], "username": row["username"],
            "display_name": row["display_name"], "role": row["role"],
        },
    }


def logout(current_user: "CurrentUser") -> None:
    try:
        with transaction() as conn:
            user_repo.increment_token_version(conn, current_user.id)
    except MySQLError:
        raise BizError(50002) from None


def me(current_user: "CurrentUser") -> dict[str, Any]:
    return {
        "user_id": current_user.id, "username": current_user.username,
        "display_name": current_user.display_name, "role": current_user.role,
        "status": current_user.status,
    }


def load_current_user(username: str, token_version: int) -> dict[str, Any]:
    row = _find_user(username)
    if row is None:
        raise BizError(30102)
    if row["status"] != "active":
        raise BizError(30103)
    if row["token_version"] != token_version:
        raise BizError(30102)
    return {key: row[key] for key in ("id", "username", "display_name", "role", "status")}
