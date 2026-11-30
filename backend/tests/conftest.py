import json
import secrets

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app

HEADERS = {"X-RentFlow-Request": "1"}


@pytest.fixture
def passwords():
    return {username: secrets.token_urlsafe(18) for username in auth.ACCOUNTS}


@pytest.fixture
def client(monkeypatch, tmp_path, passwords):
    monkeypatch.setenv("RENTFLOW_DATABASE", str(tmp_path / "ledger.sqlite3"))
    monkeypatch.setenv("RENTFLOW_DEMO_PASSWORDS", json.dumps(passwords))
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as test_client:
        assert test_client.post("/api/auth/login", json={
            "username": "demo-admin", "password": passwords["demo-admin"],
        }).status_code == 200
        yield test_client
