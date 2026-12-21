from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, Request

from core.exceptions import BizError
from core.response import generate_request_id
from core.security import decode_access_token
from domain.enums import ROLES
from services import auth_service


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str
    display_name: str
    role: str
    status: str


def get_request_id(request: Request) -> str:
    if not getattr(request.state, "request_id", None):
        request.state.request_id = generate_request_id()
    return request.state.request_id


def get_current_user(request: Request) -> CurrentUser:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise BizError(30101)
    claims = decode_access_token(header[7:].strip())
    user = CurrentUser(**auth_service.load_current_user(claims["sub"], claims["tv"]))
    request.state.user_id = user.id
    return user


def require_roles(*roles: str) -> Callable[[CurrentUser], CurrentUser]:
    if not roles or not set(roles).issubset(ROLES):
        raise ValueError("必须指定合法角色")

    def _checker(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if current_user.role not in roles:
            raise BizError(30201)
        return current_user

    return _checker
