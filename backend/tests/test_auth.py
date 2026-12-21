import time
from unittest.mock import Mock

import bcrypt
import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pymysql import OperationalError

from api.deps import get_request_id, require_roles
from core import config, database, security
from core.response import ok
from main import create_app
from services import auth_service

LOGIN = "/api/auth/login"
ME = "/api/auth/me"
LOGOUT = "/api/auth/logout"
PASSWORD = "spaced password "
HASH = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()


@pytest.fixture
def account(monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", "test-only-" * 4)
    monkeypatch.setattr(config, "JWT_EXPIRE_SECONDS", 28800)
    row = dict(id=1, username="reviewer_a", display_name="张审核", role="reviewer",
               status="active", password_hash=HASH, token_version=7)
    monkeypatch.setattr(auth_service, "_find_user",
                        lambda name: row if row and name == row["username"] else None)
    return row


@pytest.fixture
def client(account):
    app = create_app()

    # 仅在测试应用挂载探针，不提前开放业务接口。
    def probe(request_id=Depends(get_request_id)):
        return ok(request_id=request_id)

    for scope, allowed in (("workbench", ("reviewer",)), ("strategy", ("strategist",)),
                           ("audit", ("admin",)), ("simulation", ("reviewer", "strategist"))):
        app.add_api_route("/" + scope, probe, dependencies=[Depends(require_roles(*allowed))])
    return TestClient(app)


def session():
    token, _ = security.create_access_token("reviewer_a", 7)
    return {"Authorization": "Bearer " + token}


def check(response, status, code):
    body = response.json()
    assert response.status_code == status
    assert set(body) == {"code", "message", "data", "request_id"}
    assert body["request_id"] == response.headers["X-Request-Id"]
    assert body["code"] == code
    if code:
        assert body["data"] is None
    assert "password_hash" not in response.text and "token_version" not in response.text
    return body["data"]


def test_login_me(client, caplog):
    caplog.set_level("INFO", logger="risk")
    body = {"username": " reviewer_a ", "password": PASSWORD}
    data = check(client.post(LOGIN, json=body), 200, 0)
    assert set(data) == {"token", "token_type", "expires_in", "user"}
    assert data["token_type"] == "Bearer" and data["expires_in"] == 28800
    assert data["user"] == dict(user_id=1, username="reviewer_a", display_name="张审核", role="reviewer")
    claims = security.decode_access_token(data["token"])
    assert claims == dict(sub="reviewer_a", tv=7, iat=claims["iat"], exp=claims["iat"] + 28800)
    headers = {"Authorization": "Bearer " + data["token"]}
    assert check(client.get(ME, headers=headers), 200, 0) == {**data["user"], "status": "active"}
    assert all(value not in caplog.text for value in (PASSWORD, HASH, data["token"], "Authorization"))


@pytest.mark.parametrize("body", [
    {}, {"username": " ", "password": "p"}, {"username": "a", "password": ""},
    {"username": "a" * 65, "password": "p"}, {"username": "a", "password": "p" * 129},
    {"username": 1, "password": "p"}, {"username": "a", "password": None},
])
def test_invalid_input(client, body):
    check(client.post(LOGIN, json=body), 200, 10001)


def test_disabled_and_unknown(client, account):
    account["status"] = "disabled"
    for name, password in (("other", PASSWORD), ("reviewer_a", PASSWORD.strip()), ("reviewer_a", "密" * 30)):
        check(client.post(LOGIN, json=dict(username=name, password=password)), 401, 30104)
    check(client.post(LOGIN, json=dict(username="reviewer_a", password=PASSWORD)), 401, 30103)
    headers = session()
    check(client.get(ME, headers=headers), 401, 30103)
    account.clear()
    check(client.get(ME, headers=headers), 401, 30102)


@pytest.mark.parametrize("header,code", [
    ("", 30101), ("Basic other", 30101), ("Bearer   ", 30101), ("Bearer invalid", 30102),
])
def test_header(client, header, code):
    check(client.get(ME, headers={"Authorization": header}), 401, code)


@pytest.mark.parametrize("change", [
    {"exp": 1}, {"sub": " "}, {"tv": True}, {"tv": "7"}, {"tv": 8}, {"tv": None},
    {"iat": "1"}, {"exp": "9999999999"},
])
def test_invalid_claims(client, change):
    now = int(time.time())
    claims = dict(sub="reviewer_a", tv=7, iat=now, exp=now + 100)
    claims.update(change)
    if claims["tv"] is None:
        del claims["tv"]
    token = jwt.encode(claims, config.JWT_SECRET, algorithm="HS256")
    check(client.get(ME, headers={"Authorization": "Bearer " + token}), 401, 30102)


def test_other_signing_key(client, monkeypatch):
    headers = session()
    monkeypatch.setattr(config, "JWT_SECRET", "other-key-" * 4)
    check(client.get(ME, headers=headers), 401, 30102)


def test_permissions_follow_live_role(client, account):
    headers = session()
    for role, allowed in (("reviewer", {"workbench", "simulation"}),
                          ("strategist", {"strategy", "simulation"}), ("admin", {"audit"})):
        account["role"] = role
        assert check(client.get(ME, headers=headers), 200, 0)["role"] == role
        for scope in ("workbench", "strategy", "audit", "simulation"):
            expected = (200, 0) if scope in allowed else (403, 30201)
            check(client.get("/" + scope, headers=headers), *expected)
    with pytest.raises(ValueError):
        require_roles()
    with pytest.raises(ValueError):
        require_roles("other")


def test_logout_rollback(client, monkeypatch, caplog):
    conn = Mock()
    monkeypatch.setattr(database, "get_connection", lambda: conn)
    write = Mock(side_effect=OperationalError("secret-query"))
    monkeypatch.setattr(auth_service.user_repo, "increment_token_version", write)
    res = client.post(LOGOUT, headers=session())
    check(res, 500, 50002)
    write.assert_called_once_with(conn, 1)
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert "secret-query" not in caplog.text + res.text


def test_login_db_unavailable(monkeypatch):
    monkeypatch.setattr(auth_service, "get_connection", Mock(side_effect=OperationalError()))
    check(TestClient(create_app()).post(LOGIN, json=dict(username="a", password="b")), 500, 50002)


def test_password_hash():
    hashed = security.hash_password(PASSWORD)
    assert len(hashed) == 60 and security.verify_password(PASSWORD, hashed)
    assert not security.verify_password(PASSWORD, "malformed")


def test_response_model_blocks_unexpected_fields(client, monkeypatch):
    result = dict(user_id=1, username="reviewer_a", display_name="张审核", role="reviewer",
                  status="active", password_hash=HASH, token_version=7)
    monkeypatch.setattr(auth_service, "me", lambda user: result)
    data = check(client.get(ME, headers=session()), 200, 0)
    assert set(data) == {"user_id", "username", "display_name", "role", "status"}
