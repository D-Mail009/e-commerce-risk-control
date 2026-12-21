import logging
import re
import traceback
from datetime import datetime
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pymysql import OperationalError

from core import response
from core.exceptions import BizError, ERROR_MESSAGES, http_status_for_code
from main import create_app
import main


def test_common_format():
    assert response.to_bj_str(datetime(2026, 1, 1, 20)) == "2026-01-02 04:00:00"
    assert response.from_bj_str("2026-01-02 04:00:00") == datetime(2026, 1, 1, 20)
    assert response.parse_expire_at_bj("2026-01-02") == datetime(2026, 1, 2, 15, 59, 59, 999000)
    assert response.parse_expire_at_bj("2026-01-02 08:00:00").microsecond == 999000
    assert response.fmt_money("2.555") == "2.56"
    assert response.mask_phone("13812345678") == "138****5678"
    assert response.page_result([], 0, 1, 20) == {"list": [], "total": 0, "page": 1, "page_size": 20}
    with pytest.raises(BizError):
        response.fmt_money("NaN")
    with pytest.raises(BizError):
        response.from_bj_str("2026-2-29")


def test_codes():
    assert len(ERROR_MESSAGES) == 33
    for code in ERROR_MESSAGES:
        expected = 500 if code >= 50000 else 200
        if 30101 <= code <= 30104:
            expected = 401
        assert http_status_for_code(code) == {30201: 403, 30301: 404}.get(code, expected)


def test_errors_and_logs(caplog):
    app = create_app()

    @app.post("/failure")
    def failure():
        try:
            raise ValueError("secret-address")
        except ValueError as cause:
            raise RuntimeError("password_hash=private-hash") from cause

    client = TestClient(app)
    caplog.set_level(logging.INFO, logger="risk")
    res = client.post("/failure", headers={"X-Request-Id": "rid_13812345678",
                      "Authorization": "Bearer private-token"}, json={"password": "secret-body"})
    assert res.status_code == 500 and res.json()["code"] == 50001
    assert res.headers["X-Request-Id"] == res.json()["request_id"] == "rid_13812345678"
    assert "138****5678" in caplog.text and "13812345678" not in caplog.text
    for value in ("private-hash", "secret-address", "private-token", "secret-body"):
        assert value not in caplog.text + res.text
    for path in ("/missing", "/failure"):
        res = client.get(path, headers={"X-Request-Id": "bad id"})
        assert res.status_code == 404 and res.json()["code"] == 30301
        assert re.fullmatch(r"req_\d{14}_[a-f0-9]{6}", res.json()["request_id"])
        assert res.headers["X-Request-Id"] == res.json()["request_id"]


def test_lifespan_logging(monkeypatch, caplog):
    access = logging.getLogger("uvicorn.access")
    previous = access.disabled
    close = Mock()
    monkeypatch.setattr(main, "validate_startup_config", Mock())
    monkeypatch.setattr(main, "init_pool", Mock())
    monkeypatch.setattr(main, "close_pool", close)
    with TestClient(create_app()) as client:
        assert access.disabled
        result = client.post("/api/auth/login?password=hidden-query",
                             json={"password": "hidden-secret"})
        assert result.status_code == 200 and result.json()["code"] == 10001
        assert "用户名" in result.json()["message"]
        logs = " ".join(r.message for r in caplog.records if r.name == "risk")
        assert "hidden" not in logs
        for field in ("stage=login", "elapsed_ms=", "status=200", "code=10001",
                      result.json()["request_id"]):
            assert field in logs
    assert access.disabled == previous
    close.assert_called_once()


def test_database_startup_failure_is_sanitized(monkeypatch, caplog):
    monkeypatch.setattr(main, "validate_startup_config", Mock())
    monkeypatch.setattr(main, "init_pool", Mock(side_effect=OperationalError("private-dsn")))
    with pytest.raises(RuntimeError, match="连接池初始化失败") as caught:
        with TestClient(create_app()):
            pytest.fail("启动失败时不应接受请求")
    assert "private-dsn" not in caplog.text + "".join(traceback.format_exception(caught.value))
    assert "code=50002" in caplog.text
