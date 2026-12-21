import time
from typing import Any

import bcrypt
import jwt

from core import config
from core.exceptions import BizError


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(username: str, token_version: int) -> tuple[str, int]:
    now = int(time.time())
    ttl = config.JWT_EXPIRE_SECONDS
    payload = {"sub": username, "tv": int(token_version), "iat": now, "exp": now + ttl}
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM), ttl


def decode_access_token(token: str) -> dict[str, Any]:
    if not token or not token.strip():
        raise BizError(30101)
    try:
        claims = jwt.decode(
            token, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM],
            options={"require": ["sub", "tv", "iat", "exp"]},
        )
    except (jwt.InvalidTokenError, TypeError, ValueError, OverflowError):
        raise BizError(30102) from None
    if not isinstance(claims["sub"], str) or not claims["sub"].strip():
        raise BizError(30102)
    if any(type(claims[key]) is not int for key in ("tv", "iat", "exp")):
        raise BizError(30102)
    return claims
