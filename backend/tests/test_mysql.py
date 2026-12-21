"""显式设置 TEST_MYSQL=1 后，在独立临时 MySQL 上验证池、事务和真实登录。"""

import os
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from core import config, database as db
from isolated_mysql import isolated_mysql
from main import create_app
from repositories import user_repo

pytestmark = pytest.mark.skipif(os.getenv("TEST_MYSQL") != "1", reason="未启用独立 MySQL 集成测试")


@pytest.fixture(scope="module")
def client():
    with isolated_mysql() as settings, pytest.MonkeyPatch.context() as patch:
        for key, value in settings.items():
            patch.setattr(config, key, value)
        patch.setattr(config, "POOL_MIN_CACHED", 1)
        patch.setattr(config, "POOL_MAX_CONNECTIONS", 2)
        with TestClient(create_app()) as http:
            yield http


def test_real_pool(client):
    with closing(db.get_connection()) as conn:
        first = db.query_one(conn, "SELECT CONNECTION_ID() AS id")["id"]
        db.set_session_max_execution_time(conn, 300)
        assert db.query_one(conn, "SELECT @@session.max_execution_time AS ms") == {"ms": 300}
        db.set_session_max_execution_time(conn, 0)
        with closing(db.get_connection()) as other:
            db.execute(other, "KILL CONNECTION %s", (first,))
    # 轮流借出两个连接，确保已失效的连接经过探活重建。
    with closing(db.get_connection()) as a, closing(db.get_connection()) as b:
        for conn in (a, b):
            row = db.query_one(conn, "SELECT CONNECTION_ID() AS id, @@session.time_zone AS tz, @@autocommit AS ac")
            assert row["id"] != first and row["tz"] == "+00:00" and row["ac"] == 0


def test_transaction_isolation(client):
    with pytest.raises(ValueError):
        with db.transaction() as conn:
            assert user_repo.increment_token_version(conn, 2) == 1
            assert user_repo.get_by_id(conn, 2)["token_version"] == 2
            raise ValueError
    with closing(db.get_connection()) as conn:
        assert user_repo.get_by_id(conn, 2)["token_version"] == 1
        rows, total = user_repo.list_users(conn, 2, 2)
        assert total == 4 and [row["id"] for row in rows] == [3, 4]
        assert all("password_hash" not in row and "token_version" not in row for row in rows)


@pytest.mark.parametrize("name,role", [
    ("reviewer_a", "reviewer"), ("reviewer_b", "reviewer"),
    ("strategist_a", "strategist"), ("admin_a", "admin"),
])
def test_seeded_session(client, name, role):
    response = client.post("/api/auth/login", json={"username": " " + name.upper() + " ", "password": "123456"})
    data = response.json()["data"]
    assert data["user"]["username"] == name and data["user"]["role"] == role
    headers = {"Authorization": "Bearer " + data["token"]}
    assert client.get("/api/auth/me", headers=headers).json()["data"] == {**data["user"], "status": "active"}
    assert client.post("/api/auth/logout", headers=headers).json()["code"] == 0
    assert client.get("/api/auth/me", headers=headers).json()["code"] == 30102
    assert client.post("/api/auth/logout", headers=headers).json()["code"] == 30102
