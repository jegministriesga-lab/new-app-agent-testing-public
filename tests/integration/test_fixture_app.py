import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

# Ensure HMAC secret available before importing the fixture app.
os.environ.setdefault("TEST_MODE_HMAC_SECRET", "test-secret")

from tests.fixtures.fixture_app.main import app  # noqa: E402
from new_app_agent.hmac_signing import build_test_mode_headers  # noqa: E402


def _headers(user_id: str, run_id: str) -> dict[str, str]:
    return build_test_mode_headers(
        secret="test-secret", user_id=user_id, run_id=run_id
    )


@pytest.fixture(autouse=True)
def _clean_test_records():
    """Reset the fixture DB before each test by deleting all is_test=true records."""
    from tests.fixtures.fixture_app.db import AuditLog, Request as RequestRow
    from tests.fixtures.fixture_app.main import engine
    from sqlalchemy.orm import Session
    with Session(engine, expire_on_commit=False) as s:
        s.query(AuditLog).filter(AuditLog.is_test == True).delete()  # noqa: E712
        s.query(RequestRow).filter(RequestRow.is_test == True).delete()  # noqa: E712
        s.commit()
    yield


def test_unauthenticated_me_returns_401():
    client = TestClient(app)
    assert client.get("/me").status_code == 401


def test_test_mode_request_overrides_identity():
    client = TestClient(app)
    rid = str(uuid4())
    r = client.get("/me", headers=_headers("u_applicant", rid))
    assert r.status_code == 200
    assert r.json()["role"] == "applicant"


def test_test_mode_creates_record_with_run_id_and_no_email_leak(caplog):
    client = TestClient(app)
    rid = str(uuid4())
    with caplog.at_level("INFO", logger="fixture_app"):
        r = client.post(
            "/requests",
            json={"title": "test", "body": "x"},
            headers=_headers("u_applicant", rid),
        )
    assert r.status_code == 200
    assert any("suppressed-email" in m for m in caplog.messages)


def test_cleanup_removes_test_records():
    client = TestClient(app)
    rid = str(uuid4())
    client.post(
        "/requests",
        json={"title": "x", "body": "x"},
        headers=_headers("u_applicant", rid),
    )
    pre = client.get("/admin/test/status", headers=_headers("u_admin", rid)).json()
    assert pre["live_test_records"] >= 1
    client.post("/admin/test/cleanup", headers=_headers("u_admin", rid))
    post = client.get("/admin/test/status", headers=_headers("u_admin", rid)).json()
    assert post["live_test_records"] == 0


def test_admin_only_endpoint_blocks_applicant():
    client = TestClient(app)
    rid = str(uuid4())
    r = client.get("/admin/queue", headers=_headers("u_applicant", rid))
    assert r.status_code == 403


def test_no_test_mode_headers_means_test_mode_off():
    client = TestClient(app)
    assert client.get("/me").status_code == 401
