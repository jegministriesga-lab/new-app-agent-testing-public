"""Pluggable auth providers for persona health checks.

Replaces the old hardcoded PCO/fixture if/else in executor.auth_health_check.
Adding a new provider (e.g., Auth0) is one new class + one entry in
AUTH_PROVIDERS.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Optional, Protocol
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

log = logging.getLogger(__name__)


class AuthError(RuntimeError):
    pass


@dataclass(slots=True)
class PersonaSession:
    """Stored browser state for a persona, ready for the executor."""
    persona_id: str
    storage_state_json: str  # JSON serialization of cookies + localStorage


class AuthProvider(Protocol):
    name: str

    def required_secret_keys(self, persona_id: str) -> list[str]: ...
    def required_app_config_keys(self) -> list[str]: ...
    def health_check(
        self,
        *,
        app_url: str,
        app_config: dict,
        secrets: dict,
        persona_id: str,
    ) -> PersonaSession: ...


class NoAuthCheckProvider:
    """Skip OAuth entirely — relies on test-mode header override.

    Real auth bugs go uncaught; surfaced explicitly in the UI.
    """
    name = "none"

    def required_secret_keys(self, persona_id: str) -> list[str]:
        return []

    def required_app_config_keys(self) -> list[str]:
        return []

    def health_check(
        self, *, app_url: str, app_config: dict, secrets: dict, persona_id: str
    ) -> PersonaSession:
        return PersonaSession(
            persona_id=persona_id,
            storage_state_json='{"cookies":[],"origins":[]}',
        )


class PCOAuthProvider:
    """Drives PCO OAuth flow. Used by most LUC apps."""
    name = "pco"

    def required_secret_keys(self, persona_id: str) -> list[str]:
        return [f"pco_email:{persona_id}", f"pco_password:{persona_id}"]

    def required_app_config_keys(self) -> list[str]:
        return []

    def health_check(
        self, *, app_url: str, app_config: dict, secrets: dict, persona_id: str
    ) -> PersonaSession:
        email = secrets.get(f"pco_email:{persona_id}")
        password = secrets.get(f"pco_password:{persona_id}")
        if not (email and password):
            raise AuthError(f"PCO credentials missing for persona {persona_id}")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(app_url)
            page.wait_for_url("**/planningcenteronline.com/**", timeout=20000)
            page.fill('input[name="email"]', email)
            page.fill('input[name="password"]', password)
            page.click('button[type="submit"]')
            app_host = urlparse(app_url).netloc
            page.wait_for_url(f"**{app_host}**", timeout=30000)
            state = ctx.storage_state()
            ctx.close()
            return PersonaSession(persona_id=persona_id, storage_state_json=json.dumps(state))


class SupabaseAuthProvider:
    """Drives Supabase Auth email/password login on the app's login page."""
    name = "supabase"

    def required_secret_keys(self, persona_id: str) -> list[str]:
        return [f"supabase_email:{persona_id}", f"supabase_password:{persona_id}"]

    def required_app_config_keys(self) -> list[str]:
        return ["supabase_url"]

    def health_check(
        self, *, app_url: str, app_config: dict, secrets: dict, persona_id: str
    ) -> PersonaSession:
        if "supabase_url" not in app_config:
            raise AuthError("supabase_url required in app_config for SupabaseAuthProvider")
        email = secrets.get(f"supabase_email:{persona_id}")
        password = secrets.get(f"supabase_password:{persona_id}")
        if not (email and password):
            raise AuthError(f"Supabase credentials missing for persona {persona_id}")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(app_url)
            # Standard Supabase Auth UI selectors. If a target app uses a
            # custom form, this will time out — switch to provider "none".
            page.fill('input[type="email"]', email, timeout=20000)
            page.fill('input[type="password"]', password, timeout=20000)
            page.click('button[type="submit"]', timeout=20000)
            app_host = urlparse(app_url).netloc
            page.wait_for_url(f"**{app_host}**", timeout=30000)
            state = ctx.storage_state()
            ctx.close()
            return PersonaSession(persona_id=persona_id, storage_state_json=json.dumps(state))


class FixtureAuthProvider:
    """For the agent's own integration tests against the fixture FastAPI app."""
    name = "fixture"

    def required_secret_keys(self, persona_id: str) -> list[str]:
        return []  # uses persona_id directly as login_as

    def required_app_config_keys(self) -> list[str]:
        return []

    def health_check(
        self, *, app_url: str, app_config: dict, secrets: dict, persona_id: str
    ) -> PersonaSession:
        # Fixture takes the persona's user_id directly via the URL.
        login_as = secrets.get("login_as") or persona_id
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(f"{app_url}/login?as_={login_as}")
            cookies = ctx.cookies()
            if not any(c["name"] == "fixture_session" for c in cookies):
                raise AuthError("login did not set fixture_session cookie")
            state = ctx.storage_state()
            ctx.close()
            return PersonaSession(persona_id=persona_id, storage_state_json=json.dumps(state))


AUTH_PROVIDERS: dict[str, AuthProvider] = {
    "none": NoAuthCheckProvider(),
    "pco": PCOAuthProvider(),
    "supabase": SupabaseAuthProvider(),
    "fixture": FixtureAuthProvider(),
}
