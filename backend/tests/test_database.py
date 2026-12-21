from unittest.mock import Mock, call

import pytest

from core import config, database as db


def test_config(monkeypatch):
    monkeypatch.setattr(config, "DB_USER", "test")
    monkeypatch.setattr(config, "JWT_SECRET", "s" * 32)
    config.validate_startup_config()
    monkeypatch.setenv("TEST_BOOL", " YES ")
    assert config._get_env_bool("TEST_BOOL", False)
    monkeypatch.setenv("TEST_BOOL", "maybe")
    with pytest.raises(RuntimeError):
        config._get_env_bool("TEST_BOOL", False)
    with pytest.raises(RuntimeError):
        config._get_env_int("TEST_BOOL", 1)


@pytest.mark.parametrize("key,value", [
    ("DB_USER", ""), ("JWT_SECRET", "short"), ("DB_PORT", 0),
    ("POOL_MIN_CACHED", -1), ("POOL_MAX_CONNECTIONS", 0),
    ("DB_READ_TIMEOUT_SECONDS", 0), ("DECISION_BUDGET_MS", 499), ("JWT_EXPIRE_SECONDS", 59),
])
def test_invalid_settings(monkeypatch, key, value):
    monkeypatch.setattr(config, "DB_USER", "test")
    monkeypatch.setattr(config, "JWT_SECRET", "s" * 32)
    monkeypatch.setattr(config, key, value)
    with pytest.raises(RuntimeError):
        config.validate_startup_config()


def test_commit_and_nested_guard(monkeypatch):
    conn = Mock()
    monkeypatch.setattr(db, "get_connection", lambda: conn)
    with db.transaction() as borrowed:
        assert borrowed is conn
        with pytest.raises(RuntimeError, match="禁止嵌套"):
            with db.transaction():
                pytest.fail()
    assert conn.method_calls == [call.begin(), call.commit(), call.close()]


@pytest.mark.parametrize("stage", ["begin", "write", "commit"])
def test_rollback_and_release(monkeypatch, stage):
    conn = Mock()
    monkeypatch.setattr(db, "get_connection", lambda: conn)
    getattr(conn, stage).side_effect = ValueError()
    with pytest.raises(ValueError):
        with db.transaction() as borrowed:
            borrowed.write()
    assert conn.method_calls[-2:] == [call.rollback(), call.close()]
    assert not db._tx_state.in_tx
