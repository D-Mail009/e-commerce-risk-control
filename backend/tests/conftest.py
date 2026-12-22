import os

import pytest
from fastapi.testclient import TestClient

from core import config
from isolated_mysql import isolated_mysql
from main import create_app


@pytest.fixture(scope="module")
def api():
    if os.getenv("TEST_MYSQL") != "1":
        pytest.skip("未启用独立 MySQL 集成测试")
    with isolated_mysql() as settings, pytest.MonkeyPatch.context() as patch:
        for key, value in settings.items():
            patch.setattr(config, key, value)
        patch.setattr(config, "FAULT_INJECT_ENABLED", True)
        with TestClient(create_app()) as http:
            headers = {}
            for role in ("reviewer_a", "reviewer_b", "strategist_a", "admin_a"):
                token = http.post("/api/auth/login", json=dict(username=role, password="123456")).json()["data"]["token"]
                headers[role] = {"Authorization": "Bearer " + token}

            def request(path, body=None, code=0, role="reviewer_a", method=None, *, request_id=None, files=None):
                auth = headers[role].copy()
                if request_id:
                    auth["X-Request-Id"] = request_id
                resp = http.request(method or ("POST" if body is not None or files else "GET"), "/api/" + path,
                                    headers=auth, json=body, files=files)
                result = resp.json()
                if code is None:
                    return result["code"]
                assert result["code"] == code, (path, result)
                return result["data"]

            yield request
