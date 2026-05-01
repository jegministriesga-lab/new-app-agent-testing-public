"""Persona auth: real PCO OAuth + fixture-app shortcut."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Optional

from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PersonaCredential:
    """How to log into the app for a given persona."""
    persona_id: str
    # Fixture-only: drive `/login?as=<login_as>`. None for real OAuth path.
    login_as: Optional[str] = None
    # Real-OAuth fields filled in by operator (env vars).
    pco_email: Optional[str] = None
    pco_password: Optional[str] = None


@dataclass(slots=True)
class PersonaSession:
    """Stored browser state for a persona."""
    persona_id: str
    storage_state_json: str  # JSON serialization of cookies + localStorage


class AuthError(RuntimeError):
    pass


def fixture_login(*, base_url: str, credential: PersonaCredential) -> PersonaSession:
    """Drive the fixture app's `/login?as=` endpoint."""
    if not credential.login_as:
        raise AuthError("fixture_login requires credential.login_as")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(f"{base_url}/login?as_={credential.login_as}")
        # Verify the cookie landed.
        cookies = ctx.cookies()
        if not any(c["name"] == "fixture_session" for c in cookies):
            raise AuthError("login did not set fixture_session cookie")
        state = ctx.storage_state()
        ctx.close()
        return PersonaSession(
            persona_id=credential.persona_id,
            storage_state_json=json.dumps(state),
        )


def real_pco_oauth_login(*, app_login_url: str, credential: PersonaCredential) -> PersonaSession:
    """Real PCO OAuth path. Requires PCO email/password.

    The exact steps depend on each app's OAuth integration. This implementation
    drives the most common shape: navigate to the app's login URL, follow the
    redirect to PCO, fill email + password, submit, follow redirect back to app,
    verify post-login.
    """
    if not (credential.pco_email and credential.pco_password):
        raise AuthError("real_pco_oauth_login requires pco_email + pco_password")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(app_login_url)
        page.wait_for_url("**/planningcenteronline.com/**", timeout=20000)
        page.fill('input[name="email"]', credential.pco_email)
        page.fill('input[name="password"]', credential.pco_password)
        page.click('button[type="submit"]')
        # Wait for redirect back to app domain.
        from urllib.parse import urlparse
        app_host = urlparse(app_login_url).netloc
        page.wait_for_url(f"**{app_host}**", timeout=30000)
        state = ctx.storage_state()
        ctx.close()
        return PersonaSession(
            persona_id=credential.persona_id,
            storage_state_json=json.dumps(state),
        )
