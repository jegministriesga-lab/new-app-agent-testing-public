"""Test-mode middleware for the fixture app.

This is a reference implementation of section 3 of the design spec.
Mirror this pattern in real apps.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Optional

from fastapi import Request
from new_app_agent.hmac_signing import (
    H_RUN_ID,
    H_SIGNATURE,
    H_TEST_MODE,
    H_TIMESTAMP,
    H_USER_ID,
    verify,
)

log = logging.getLogger("fixture_app.auth")

# In-memory user roster for the fixture. Real apps consult PCO.
USERS = {
    "u_applicant": {"id": "u_applicant", "role": "applicant"},
    "u_reviewer":  {"id": "u_reviewer",  "role": "reviewer"},
    "u_admin":     {"id": "u_admin",     "role": "admin"},
}


@dataclass(slots=True)
class TestModeContext:
    user_id: str
    run_id: str


def _verify_test_mode(request: Request) -> Optional[TestModeContext]:
    secret = os.environ.get("TEST_MODE_HMAC_SECRET")
    if not secret:
        return None
    h = request.headers
    if h.get(H_TEST_MODE) != "1":
        return None
    user_id = h.get(H_USER_ID, "")
    run_id = h.get(H_RUN_ID, "")
    timestamp = h.get(H_TIMESTAMP, "")
    signature = h.get(H_SIGNATURE, "")
    if not (user_id and run_id and timestamp and signature):
        return None
    if not verify(
        secret=secret,
        test_mode="1",
        user_id=user_id,
        run_id=run_id,
        timestamp=timestamp,
        signature=signature,
    ):
        log.warning("test-mode signature verification failed")
        return None
    log.info(
        "test-mode request: run_id=%s user_id=%s path=%s",
        run_id, user_id, request.url.path,
    )
    return TestModeContext(user_id=user_id, run_id=run_id)


def resolve_user(request: Request) -> tuple[Optional[dict], Optional[TestModeContext]]:
    """Return (user_dict, test_ctx). user is None if not authenticated."""
    test_ctx = _verify_test_mode(request)
    if test_ctx:
        user = USERS.get(test_ctx.user_id)
        return user, test_ctx
    # Fall back to fixture-only session cookie.
    session_user = request.cookies.get("fixture_session")
    return USERS.get(session_user) if session_user else None, None
