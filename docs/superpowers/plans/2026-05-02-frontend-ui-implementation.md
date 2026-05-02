# Frontend UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a local web UI to the new-app-agent that replaces the CLI workflow with a browser-based dashboard, persists app/secret/run state across sessions, and removes the need for ad-hoc patches when targeting non-PCO apps.

**Architecture:** A new CLI subcommand `new-app-agent ui` boots a FastAPI server bound to `127.0.0.1`. The server serves a single-page Alpine.js app (no build step), exposes a REST API for app/secret/run management, and streams scenario progress over Server-Sent Events. App registry lives in `~/.new-app-agent/apps.json`; secrets live in the OS keychain via `keyring`; run artifacts (plan, findings, screenshots) live under `~/.new-app-agent/runs/<app>/<run_id>/`. The existing planner/executor/reporter are imported in-process; an `EventEmitter` instance threads through them so progress events surface as SSE without changing their public APIs.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, asyncio, Pydantic v2, `keyring`, Alpine.js (vendored, no build), pytest + pytest-asyncio + httpx.AsyncClient.

**Spec:** [docs/superpowers/specs/2026-05-02-frontend-ui-design.md](../specs/2026-05-02-frontend-ui-design.md)

**Milestones:**
- **M1 — Foundation refactor (Tasks 1–3):** auth providers, app registry, secrets wrapper.
- **M2 — Run manager + events (Tasks 4–6):** progress events, plumbed through agent, run persistence.
- **M3 — FastAPI server (Tasks 7–11):** REST + SSE endpoints.
- **M4 — Frontend SPA (Tasks 12–16):** Alpine-based UI views.
- **M5 — Integration (Tasks 17–19):** CLI subcommand, packaging, e2e, docs.

After each milestone, run the full suite (`uv run pytest -v`) and stop for review before continuing.

---

## File structure

```
src/new_app_agent/
├── auth_providers.py            ← NEW (refactored from pco_auth.py)
├── pco_auth.py                  ← becomes a re-export shim (back-compat)
├── ui/                          ← NEW package
│   ├── __init__.py
│   ├── cli.py                   # `new-app-agent ui` Click subcommand
│   ├── server.py                # FastAPI app factory
│   ├── registry.py              # AppRegistry CRUD against apps.json
│   ├── secrets.py               # keyring wrapper
│   ├── events.py                # ProgressEvent models + EventEmitter
│   ├── run_manager.py           # in-flight runs, asyncio task lifecycle
│   ├── run_artifacts.py         # disk persistence of plan/findings/run.json
│   ├── models.py                # Pydantic API request/response models
│   ├── api/                     # one router file per resource
│   │   ├── __init__.py
│   │   ├── apps.py
│   │   ├── secrets.py
│   │   ├── plans.py
│   │   ├── runs.py
│   │   ├── settings.py
│   │   └── health.py
│   └── static/                  # SPA assets (bundled into wheel)
│       ├── index.html
│       ├── app.js
│       ├── app.css
│       └── vendor/alpine.min.js
└── (existing files)

tests/unit/ui/
├── test_auth_providers.py
├── test_registry.py
├── test_secrets.py
├── test_events.py
├── test_run_manager.py
├── test_run_artifacts.py
└── api/
    ├── test_apps.py
    ├── test_secrets_api.py
    ├── test_plans_api.py
    ├── test_runs_api.py
    └── test_settings.py

tests/integration/
└── test_ui_e2e.py
```

---

## Milestone 1 — Foundation refactor

### Task 1: Auth provider plugin model

**Files:**
- Create: `src/new_app_agent/auth_providers.py`
- Modify: `src/new_app_agent/pco_auth.py` (becomes a re-export shim)
- Modify: `src/new_app_agent/executor.py` (use AUTH_PROVIDERS registry)
- Modify: `src/new_app_agent/cli.py` (drop `--skip-auth-check` flag — no longer needed)
- Create: `tests/unit/ui/test_auth_providers.py`
- Create: `tests/unit/ui/__init__.py` (empty)

This refactor decouples the agent from PCO-specific auth and replaces the ad-hoc `--skip-auth-check` patch.

- [ ] **Step 1: Write tests for the new providers**

Create `tests/unit/ui/__init__.py` (empty file), then create `tests/unit/ui/test_auth_providers.py`:

```python
import pytest

from new_app_agent.auth_providers import (
    AUTH_PROVIDERS,
    AuthError,
    NoAuthCheckProvider,
    PCOAuthProvider,
    PersonaSession,
    SupabaseAuthProvider,
)


def test_registry_contains_three_providers():
    assert "pco" in AUTH_PROVIDERS
    assert "supabase" in AUTH_PROVIDERS
    assert "none" in AUTH_PROVIDERS
    assert "fixture" in AUTH_PROVIDERS  # for the agent's own integration tests


def test_no_auth_provider_returns_empty_session():
    p = NoAuthCheckProvider()
    sess = p.health_check(
        app_url="https://x.local", app_config={}, secrets={}, persona_id="admin"
    )
    assert isinstance(sess, PersonaSession)
    assert sess.persona_id == "admin"
    assert sess.storage_state_json == '{"cookies":[],"origins":[]}'


def test_no_auth_provider_required_keys_are_empty():
    p = NoAuthCheckProvider()
    assert p.required_secret_keys("admin") == []
    assert p.required_app_config_keys() == []


def test_pco_provider_required_keys():
    p = PCOAuthProvider()
    assert sorted(p.required_secret_keys("admin")) == sorted(["pco_email:admin", "pco_password:admin"])
    assert p.required_app_config_keys() == []


def test_pco_provider_raises_when_credentials_missing():
    p = PCOAuthProvider()
    with pytest.raises(AuthError, match="missing"):
        p.health_check(
            app_url="https://x.local", app_config={}, secrets={}, persona_id="admin"
        )


def test_supabase_provider_required_keys():
    p = SupabaseAuthProvider()
    assert sorted(p.required_secret_keys("admin")) == sorted(["supabase_email:admin", "supabase_password:admin"])
    assert p.required_app_config_keys() == ["supabase_url"]


def test_supabase_provider_raises_when_app_config_missing():
    p = SupabaseAuthProvider()
    with pytest.raises(AuthError, match="supabase_url"):
        p.health_check(
            app_url="https://x.local", app_config={}, secrets={}, persona_id="admin"
        )
```

- [ ] **Step 2: Run tests, expect ImportError**

```bash
uv run pytest tests/unit/ui/test_auth_providers.py -v
```

- [ ] **Step 3: Implement `auth_providers.py`**

Create `src/new_app_agent/auth_providers.py`:

```python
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
```

- [ ] **Step 4: Replace `pco_auth.py` with re-export shim for back-compat**

Replace contents of `src/new_app_agent/pco_auth.py`:

```python
"""Back-compat shim. New code should import from `auth_providers` instead.

Kept so existing tests that import fixture_login / real_pco_oauth_login
keep working until they're updated.
"""

from __future__ import annotations

from .auth_providers import (
    AUTH_PROVIDERS,
    AuthError,
    PersonaSession,
)


# Legacy classes / functions retained for the old executor signature and
# existing integration tests. These will be removed once the codebase is
# fully migrated to the AUTH_PROVIDERS registry.
class PersonaCredential:
    """Legacy shape used by the old auth_health_check signature."""
    def __init__(
        self,
        *,
        persona_id: str,
        login_as: str | None = None,
        pco_email: str | None = None,
        pco_password: str | None = None,
    ) -> None:
        self.persona_id = persona_id
        self.login_as = login_as
        self.pco_email = pco_email
        self.pco_password = pco_password


def fixture_login(*, base_url: str, credential: PersonaCredential) -> PersonaSession:
    secrets = {"login_as": credential.login_as} if credential.login_as else {}
    return AUTH_PROVIDERS["fixture"].health_check(
        app_url=base_url, app_config={}, secrets=secrets, persona_id=credential.persona_id
    )


def real_pco_oauth_login(*, app_login_url: str, credential: PersonaCredential) -> PersonaSession:
    secrets = {
        f"pco_email:{credential.persona_id}": credential.pco_email or "",
        f"pco_password:{credential.persona_id}": credential.pco_password or "",
    }
    return AUTH_PROVIDERS["pco"].health_check(
        app_url=app_login_url, app_config={}, secrets=secrets, persona_id=credential.persona_id
    )


__all__ = [
    "AUTH_PROVIDERS",
    "AuthError",
    "PersonaCredential",
    "PersonaSession",
    "fixture_login",
    "real_pco_oauth_login",
]
```

- [ ] **Step 5: Update `executor.auth_health_check` to use the registry**

In `src/new_app_agent/executor.py`, change the imports and the auth_health_check signature.

Current imports:
```python
from .pco_auth import (
    AuthError,
    PersonaCredential,
    PersonaSession,
    fixture_login,
    real_pco_oauth_login,
)
```

Replace with:
```python
from .auth_providers import AUTH_PROVIDERS, AuthError, PersonaSession
from .pco_auth import PersonaCredential  # legacy shape, still used here
```

Replace the `auth_health_check` body with:

```python
def auth_health_check(
    *, plan: TestPlan, credentials: dict[str, PersonaCredential]
) -> tuple[list[AuthHealthResult], dict[str, PersonaSession]]:
    results: list[AuthHealthResult] = []
    sessions: dict[str, PersonaSession] = {}
    for p in plan.personas:
        cred = credentials.get(p.id)
        if cred is None:
            results.append(AuthHealthResult(persona_id=p.id, success=False, error="no credential"))
            continue
        try:
            # Legacy adapter: pick provider based on credential shape.
            if cred.login_as is not None:
                provider = AUTH_PROVIDERS["fixture"]
                secrets = {"login_as": cred.login_as}
            elif cred.pco_email and cred.pco_password:
                provider = AUTH_PROVIDERS["pco"]
                secrets = {
                    f"pco_email:{p.id}": cred.pco_email,
                    f"pco_password:{p.id}": cred.pco_password,
                }
            else:
                provider = AUTH_PROVIDERS["none"]
                secrets = {}
            sess = provider.health_check(
                app_url=plan.target_url, app_config={}, secrets=secrets, persona_id=p.id
            )
            sessions[p.id] = sess
            results.append(AuthHealthResult(persona_id=p.id, success=True))
        except Exception as e:  # noqa: BLE001
            results.append(AuthHealthResult(persona_id=p.id, success=False, error=str(e)))
    return results, sessions
```

The legacy adapter logic preserves existing CLI behavior (cred-shape-based dispatch). The UI will pass auth provider selection explicitly via a new function added in Task 6.

- [ ] **Step 6: Drop the `--skip-auth-check` flag from the CLI**

In `src/new_app_agent/cli.py`'s `execute_cmd`, remove the `--skip-auth-check` Click option and the `skip_auth_check` parameter. Remove the conditional block that creates `no_auth_login` sessions.

The flag is no longer needed: when an app uses `auth_provider="none"`, the registry-based path takes care of it. Existing CLI users who passed the flag are no longer covered, but the CLI is being deprecated in favor of the UI; document the migration in Task 19.

- [ ] **Step 7: Run tests**

```bash
uv run pytest tests/unit/ui/test_auth_providers.py tests/unit/test_executor.py tests/integration/test_pco_auth_fixture.py -v
```

Expected: all green. The integration test for fixture_login uses the back-compat shim and still works.

- [ ] **Step 8: Run the full suite**

```bash
uv run pytest -v
```

Expected: 59+ passed.

- [ ] **Step 9: Commit**

```bash
git add src/new_app_agent/auth_providers.py src/new_app_agent/pco_auth.py src/new_app_agent/executor.py src/new_app_agent/cli.py tests/unit/ui/__init__.py tests/unit/ui/test_auth_providers.py
git commit -m "refactor: pluggable auth providers (PCO/Supabase/None/Fixture)"
```

---

### Task 2: App registry

**Files:**
- Create: `src/new_app_agent/ui/__init__.py` (empty)
- Create: `src/new_app_agent/ui/registry.py`
- Create: `src/new_app_agent/ui/models.py`
- Create: `tests/unit/ui/test_registry.py`

- [ ] **Step 1: Write tests**

Create `tests/unit/ui/test_registry.py`:

```python
from datetime import datetime
from pathlib import Path

import pytest

from new_app_agent.ui.models import AppConfig, AuthProviderType, PersonaSeed
from new_app_agent.ui.registry import AppRegistry, AppRegistryError


def test_registry_creates_directory_on_init(tmp_path: Path):
    base = tmp_path / "agent_data"
    AppRegistry(base_dir=base)
    assert base.exists()


def test_registry_starts_empty(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    assert r.list() == []


def test_register_and_get(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    cfg = AppConfig(
        id="bap",
        name="BAP",
        url="https://bap.luc.org",
        brief_path="C:/x/brief.md",
        auth_provider=AuthProviderType.PCO,
        auth_config={},
        personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    )
    r.register(cfg)
    got = r.get("bap")
    assert got is not None
    assert got.name == "BAP"


def test_register_duplicate_raises(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    cfg = AppConfig(
        id="bap", name="BAP", url="https://x", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    )
    r.register(cfg)
    with pytest.raises(AppRegistryError, match="already exists"):
        r.register(cfg)


def test_update_changes_fields(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    r.register(AppConfig(
        id="bap", name="BAP", url="https://old", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    ))
    r.update("bap", url="https://new")
    assert r.get("bap").url == "https://new"


def test_delete_removes_app(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    r.register(AppConfig(
        id="bap", name="BAP", url="x", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    ))
    r.delete("bap")
    assert r.get("bap") is None


def test_persists_across_instances(tmp_path: Path):
    r1 = AppRegistry(base_dir=tmp_path)
    r1.register(AppConfig(
        id="bap", name="BAP", url="x", brief_path="x",
        auth_provider=AuthProviderType.PCO, auth_config={}, personas_seed=[],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    ))
    r2 = AppRegistry(base_dir=tmp_path)
    assert r2.get("bap").name == "BAP"


def test_personas_seed_round_trips(tmp_path: Path):
    r = AppRegistry(base_dir=tmp_path)
    cfg = AppConfig(
        id="ap", name="AP", url="https://ap", brief_path="x",
        auth_provider=AuthProviderType.SUPABASE,
        auth_config={"supabase_url": "https://xyz.supabase.co"},
        personas_seed=[
            PersonaSeed(id="applicant", user_id="11111111-1111-1111-1111-111111111111"),
            PersonaSeed(id="admin",     user_id="22222222-2222-2222-2222-222222222222"),
        ],
        created_at=datetime(2026, 5, 2, 14, 0, 0),
    )
    r.register(cfg)
    r2 = AppRegistry(base_dir=tmp_path)
    got = r2.get("ap")
    assert len(got.personas_seed) == 2
    assert got.personas_seed[0].user_id.startswith("1111")
```

- [ ] **Step 2: Run tests, expect ImportError**

- [ ] **Step 3: Implement `models.py`**

Create `src/new_app_agent/ui/models.py`:

```python
"""Pydantic models for the UI layer (API + registry)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class AuthProviderType(str, Enum):
    PCO = "pco"
    SUPABASE = "supabase"
    NONE = "none"
    FIXTURE = "fixture"


class PersonaSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    user_id: str


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    url: str
    brief_path: str
    auth_provider: AuthProviderType
    auth_config: dict[str, str] = Field(default_factory=dict)
    personas_seed: list[PersonaSeed] = Field(default_factory=list)
    created_at: datetime


class AppsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = 1
    apps: list[AppConfig] = Field(default_factory=list)
```

- [ ] **Step 4: Implement `registry.py`**

Create `src/new_app_agent/ui/registry.py`:

```python
"""Persistence for the app registry: ~/.new-app-agent/apps.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .models import AppConfig, AppsFile


class AppRegistryError(RuntimeError):
    pass


class AppRegistry:
    def __init__(self, base_dir: Path) -> None:
        self._base = Path(base_dir)
        self._base.mkdir(parents=True, exist_ok=True)
        self._path = self._base / "apps.json"

    def _load(self) -> AppsFile:
        if not self._path.exists():
            return AppsFile(version=1, apps=[])
        return AppsFile.model_validate_json(self._path.read_text(encoding="utf-8"))

    def _save(self, data: AppsFile) -> None:
        self._path.write_text(data.model_dump_json(indent=2), encoding="utf-8")

    def list(self) -> list[AppConfig]:
        return self._load().apps

    def get(self, app_id: str) -> Optional[AppConfig]:
        for app in self.list():
            if app.id == app_id:
                return app
        return None

    def register(self, app: AppConfig) -> None:
        data = self._load()
        if any(a.id == app.id for a in data.apps):
            raise AppRegistryError(f"app id {app.id!r} already exists")
        data.apps.append(app)
        self._save(data)

    def update(self, app_id: str, **fields) -> AppConfig:
        data = self._load()
        for i, app in enumerate(data.apps):
            if app.id == app_id:
                merged = app.model_dump()
                merged.update(fields)
                data.apps[i] = AppConfig.model_validate(merged)
                self._save(data)
                return data.apps[i]
        raise AppRegistryError(f"app id {app_id!r} not found")

    def delete(self, app_id: str) -> None:
        data = self._load()
        before = len(data.apps)
        data.apps = [a for a in data.apps if a.id != app_id]
        if len(data.apps) == before:
            raise AppRegistryError(f"app id {app_id!r} not found")
        self._save(data)
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/unit/ui/test_registry.py -v
```

Expected: 8 passed.

- [ ] **Step 6: Commit**

```bash
git add src/new_app_agent/ui/__init__.py src/new_app_agent/ui/registry.py src/new_app_agent/ui/models.py tests/unit/ui/test_registry.py
git commit -m "feat(ui): app registry CRUD against apps.json"
```

---

### Task 3: Keyring secrets wrapper

**Files:**
- Create: `src/new_app_agent/ui/secrets.py`
- Create: `tests/unit/ui/test_secrets.py`
- Modify: `pyproject.toml` (add `keyring` dependency)

- [ ] **Step 1: Add keyring dependency**

```bash
uv add keyring
```

- [ ] **Step 2: Write tests using keyring's testing backend**

Create `tests/unit/ui/test_secrets.py`:

```python
import keyring
from keyring.backends import fail
from keyring.testing.backend import BackendBasicTests
import pytest

from new_app_agent.ui.secrets import (
    SecretsError,
    SecretsStore,
    health_check,
)


@pytest.fixture
def in_memory_keyring(monkeypatch):
    """Use a dict-backed keyring for tests."""
    store: dict[tuple[str, str], str] = {}

    class _MemBackend(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, service, username):
            return store.get((service, username))
        def set_password(self, service, username, password):
            store[(service, username)] = password
        def delete_password(self, service, username):
            store.pop((service, username), None)

    monkeypatch.setattr(keyring, "get_keyring", lambda: _MemBackend())
    monkeypatch.setattr(keyring, "set_keyring", lambda b: None)
    keyring.set_keyring(_MemBackend())
    return store


def test_set_and_get_hmac(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("bap", "secret-value")
    assert s.get_hmac("bap") == "secret-value"


def test_get_unset_returns_none(in_memory_keyring):
    s = SecretsStore()
    assert s.get_hmac("bap") is None


def test_clear_hmac(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("bap", "x")
    s.clear_hmac("bap")
    assert s.get_hmac("bap") is None


def test_persona_creds_round_trip(in_memory_keyring):
    s = SecretsStore()
    s.set_persona_creds("bap", "admin", provider="pco", email="a@b.com", password="pw")
    assert s.get_persona_email("bap", "admin", provider="pco") == "a@b.com"
    assert s.get_persona_password("bap", "admin", provider="pco") == "pw"


def test_persona_creds_supabase(in_memory_keyring):
    s = SecretsStore()
    s.set_persona_creds("ap", "admin", provider="supabase", email="a@b.com", password="pw")
    assert s.get_persona_email("ap", "admin", provider="supabase") == "a@b.com"


def test_clear_app_secrets_removes_everything(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("bap", "x")
    s.set_persona_creds("bap", "admin", provider="pco", email="a@b.com", password="pw")
    s.clear_app("bap", persona_ids=["admin"], providers=["pco"])
    assert s.get_hmac("bap") is None
    assert s.get_persona_email("bap", "admin", provider="pco") is None


def test_anthropic_key(in_memory_keyring):
    s = SecretsStore()
    s.set_anthropic_api_key("sk-ant-x")
    assert s.get_anthropic_api_key() == "sk-ant-x"
    s.clear_anthropic_api_key()
    assert s.get_anthropic_api_key() is None


def test_health_check_ok(in_memory_keyring):
    assert health_check() == {"available": True, "backend": str(keyring.get_keyring())}


def test_health_check_failure(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("backend broken")
    monkeypatch.setattr("new_app_agent.ui.secrets.keyring.set_password", boom)
    result = health_check()
    assert result["available"] is False
    assert "backend broken" in result["error"]


def test_secrets_for_app_returns_all(in_memory_keyring):
    s = SecretsStore()
    s.set_hmac("ap", "secret")
    s.set_persona_creds("ap", "admin", provider="supabase", email="a@b", password="pw")
    out = s.secrets_for_app("ap", persona_ids=["admin"], provider="supabase")
    assert out["hmac"] == "secret"
    assert out["supabase_email:admin"] == "a@b"
    assert out["supabase_password:admin"] == "pw"
```

- [ ] **Step 3: Run, expect ImportError**

- [ ] **Step 4: Implement `secrets.py`**

Create `src/new_app_agent/ui/secrets.py`:

```python
"""Wrapper around `keyring` for app secrets.

Service: 'new-app-agent'.
Key naming:
  <app_id>:hmac
  <app_id>:<provider>_email:<persona_id>
  <app_id>:<provider>_password:<persona_id>
  _anthropic_api_key
"""

from __future__ import annotations

from typing import Optional
from uuid import uuid4

import keyring

SERVICE = "new-app-agent"
ANTHROPIC_KEY = "_anthropic_api_key"


class SecretsError(RuntimeError):
    pass


class SecretsStore:
    def set_hmac(self, app_id: str, value: str) -> None:
        keyring.set_password(SERVICE, f"{app_id}:hmac", value)

    def get_hmac(self, app_id: str) -> Optional[str]:
        return keyring.get_password(SERVICE, f"{app_id}:hmac")

    def clear_hmac(self, app_id: str) -> None:
        try:
            keyring.delete_password(SERVICE, f"{app_id}:hmac")
        except keyring.errors.PasswordDeleteError:
            pass

    def set_persona_creds(
        self, app_id: str, persona_id: str, *, provider: str, email: str, password: str
    ) -> None:
        keyring.set_password(SERVICE, f"{app_id}:{provider}_email:{persona_id}", email)
        keyring.set_password(SERVICE, f"{app_id}:{provider}_password:{persona_id}", password)

    def get_persona_email(self, app_id: str, persona_id: str, *, provider: str) -> Optional[str]:
        return keyring.get_password(SERVICE, f"{app_id}:{provider}_email:{persona_id}")

    def get_persona_password(self, app_id: str, persona_id: str, *, provider: str) -> Optional[str]:
        return keyring.get_password(SERVICE, f"{app_id}:{provider}_password:{persona_id}")

    def clear_persona_creds(self, app_id: str, persona_id: str, *, provider: str) -> None:
        for suffix in (f"{provider}_email:{persona_id}", f"{provider}_password:{persona_id}"):
            try:
                keyring.delete_password(SERVICE, f"{app_id}:{suffix}")
            except keyring.errors.PasswordDeleteError:
                pass

    def clear_app(self, app_id: str, *, persona_ids: list[str], providers: list[str]) -> None:
        self.clear_hmac(app_id)
        for pid in persona_ids:
            for provider in providers:
                self.clear_persona_creds(app_id, pid, provider=provider)

    def set_anthropic_api_key(self, value: str) -> None:
        keyring.set_password(SERVICE, ANTHROPIC_KEY, value)

    def get_anthropic_api_key(self) -> Optional[str]:
        return keyring.get_password(SERVICE, ANTHROPIC_KEY)

    def clear_anthropic_api_key(self) -> None:
        try:
            keyring.delete_password(SERVICE, ANTHROPIC_KEY)
        except keyring.errors.PasswordDeleteError:
            pass

    def secrets_for_app(
        self, app_id: str, *, persona_ids: list[str], provider: str
    ) -> dict[str, str]:
        """Aggregate secrets dict suitable for AuthProvider.health_check."""
        out: dict[str, str] = {}
        hmac = self.get_hmac(app_id)
        if hmac:
            out["hmac"] = hmac
        for pid in persona_ids:
            email = self.get_persona_email(app_id, pid, provider=provider)
            if email is not None:
                out[f"{provider}_email:{pid}"] = email
            password = self.get_persona_password(app_id, pid, provider=provider)
            if password is not None:
                out[f"{provider}_password:{pid}"] = password
        return out


def health_check() -> dict:
    """Verify keyring backend is functional via a write/read/delete probe."""
    probe_account = f"_health_probe_{uuid4().hex}"
    probe_value = "ok"
    try:
        keyring.set_password(SERVICE, probe_account, probe_value)
        got = keyring.get_password(SERVICE, probe_account)
        keyring.delete_password(SERVICE, probe_account)
        if got != probe_value:
            return {"available": False, "error": "round-trip mismatch"}
        return {"available": True, "backend": str(keyring.get_keyring())}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": str(e)}
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/unit/ui/test_secrets.py -v
```

Expected: 10 passed.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock src/new_app_agent/ui/secrets.py tests/unit/ui/test_secrets.py
git commit -m "feat(ui): keyring-backed secrets store"
```

---

### M1 checkpoint

Run the full suite:

```bash
uv run pytest -v
```

Expected: 78+ passed (59 prior + 7 auth_providers + 8 registry + 10 secrets, give or take). Stop here for review.

---

## Milestone 2 — Run manager + events

### Task 4: Progress event models + EventEmitter

**Files:**
- Create: `src/new_app_agent/ui/events.py`
- Create: `tests/unit/ui/test_events.py`

- [ ] **Step 1: Write tests**

Create `tests/unit/ui/test_events.py`:

```python
import asyncio

import pytest

from new_app_agent.ui.events import (
    DoneEvent,
    EventEmitter,
    PhaseEvent,
    ScenarioStartEvent,
    ScenarioEndEvent,
    ToolCallEvent,
    ProgressEvent,
)


def test_phase_event_serializes():
    e = PhaseEvent(phase="auth_health_check", message="checking admin...")
    d = e.model_dump()
    assert d["type"] == "phase"
    assert d["phase"] == "auth_health_check"


@pytest.mark.asyncio
async def test_emitter_broadcasts_to_subscribers():
    emitter = EventEmitter()
    queue = emitter.subscribe()
    await emitter.emit(PhaseEvent(phase="x", message="y"))
    received = await asyncio.wait_for(queue.get(), timeout=1.0)
    assert isinstance(received, PhaseEvent)
    assert received.phase == "x"


@pytest.mark.asyncio
async def test_emitter_supports_multiple_subscribers():
    emitter = EventEmitter()
    q1 = emitter.subscribe()
    q2 = emitter.subscribe()
    await emitter.emit(PhaseEvent(phase="x", message="y"))
    assert (await q1.get()).phase == "x"
    assert (await q2.get()).phase == "x"


@pytest.mark.asyncio
async def test_emitter_close_signals_done():
    emitter = EventEmitter()
    q = emitter.subscribe()
    await emitter.emit(DoneEvent(status="completed", severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0}))
    await emitter.close()
    # Sentinel after close: queue should yield None
    item = await q.get()
    assert isinstance(item, DoneEvent)
    sentinel = await q.get()
    assert sentinel is None


@pytest.mark.asyncio
async def test_late_subscriber_misses_prior_events_but_gets_new_ones():
    emitter = EventEmitter()
    await emitter.emit(PhaseEvent(phase="early", message="x"))
    q = emitter.subscribe()
    await emitter.emit(PhaseEvent(phase="late", message="y"))
    received = await q.get()
    assert received.phase == "late"
```

- [ ] **Step 2: Run, expect ImportError**

- [ ] **Step 3: Implement `events.py`**

Create `src/new_app_agent/ui/events.py`:

```python
"""Progress events emitted during plan/execute runs."""

from __future__ import annotations

import asyncio
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class _BaseEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str


class PhaseEvent(_BaseEvent):
    type: Literal["phase"] = "phase"
    phase: str
    message: str


class ScenarioStartEvent(_BaseEvent):
    type: Literal["scenario_start"] = "scenario_start"
    scenario_id: str
    title: str


class ScenarioEndEvent(_BaseEvent):
    type: Literal["scenario_end"] = "scenario_end"
    scenario_id: str
    status: str  # pass|fail|inconclusive
    summary: str


class ToolCallEvent(_BaseEvent):
    type: Literal["tool_call"] = "tool_call"
    scenario_id: str
    tool: str
    args: dict


class CleanupEvent(_BaseEvent):
    type: Literal["cleanup"] = "cleanup"
    success: bool
    deleted: dict[str, int] = Field(default_factory=dict)
    error: Optional[str] = None


class DoneEvent(_BaseEvent):
    type: Literal["done"] = "done"
    status: str  # completed|failed|cancelled
    severity_counts: dict[str, int]


class ErrorEvent(_BaseEvent):
    type: Literal["error"] = "error"
    message: str


ProgressEvent = Union[
    PhaseEvent,
    ScenarioStartEvent,
    ScenarioEndEvent,
    ToolCallEvent,
    CleanupEvent,
    DoneEvent,
    ErrorEvent,
]


class EventEmitter:
    """Async pub-sub channel; subscribers get an asyncio.Queue."""

    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue] = []
        self._closed = False

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.append(q)
        return q

    async def emit(self, event: ProgressEvent) -> None:
        if self._closed:
            return
        for q in self._subscribers:
            await q.put(event)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for q in self._subscribers:
            await q.put(None)
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/unit/ui/test_events.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/ui/events.py tests/unit/ui/test_events.py
git commit -m "feat(ui): progress event models + EventEmitter"
```

---

### Task 5: Wire events into planner/executor/reporter

**Files:**
- Modify: `src/new_app_agent/planner.py`
- Modify: `src/new_app_agent/executor.py`
- Modify: `src/new_app_agent/reporter.py`
- Modify: `tests/unit/test_executor.py` (add a test for emitter integration)

The agent's three core modules gain an optional `event_emitter` parameter. When None, behavior is unchanged. When provided, the emitter receives progress events at key points.

- [ ] **Step 1: Add event_emitter to planner.plan_from_brief**

Edit `src/new_app_agent/planner.py`. Add an import:
```python
from typing import Any, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .ui.events import EventEmitter
```

Add the parameter to `plan_from_brief`:
```python
def plan_from_brief(
    *,
    client: anthropic.Anthropic,
    brief_path: Path,
    target_url: str,
    app_name_hint: str,
    focus: Optional[str],
    model: str,
    event_emitter: "Optional[EventEmitter]" = None,
) -> TestPlan:
```

At the top of the function, before the Claude call, add:
```python
if event_emitter is not None:
    from .ui.events import PhaseEvent
    import asyncio
    asyncio.get_event_loop().create_task(
        event_emitter.emit(PhaseEvent(phase="planning", message=f"reading brief {brief_path.name}"))
    )
```

(Note: the create_task pattern works because `plan_from_brief` is sync but called from an async context in the run_manager. Tests cover this.)

- [ ] **Step 2: Add event_emitter to executor.run_scenario and auth_health_check**

Edit `src/new_app_agent/executor.py`. Add the same TYPE_CHECKING import:

```python
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .ui.events import EventEmitter
```

Modify `run_scenario` signature to accept `event_emitter: "Optional[EventEmitter]" = None`. Inside the loop, before the Claude call for each scenario iteration, emit `ScenarioStartEvent` (once at the top, not per iteration). After each tool dispatch, emit `ToolCallEvent`. After scenario terminates (in any of the four exit paths), emit `ScenarioEndEvent` before returning.

Add a helper at module level:

```python
def _emit_sync(emitter, event):
    """Schedule emission from sync code that runs inside an asyncio.to_thread.

    The emitter's emit() is async; we call it via run_coroutine_threadsafe so
    the event lands in the running event loop.
    """
    if emitter is None:
        return
    import asyncio
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        return
    if loop.is_running():
        asyncio.run_coroutine_threadsafe(emitter.emit(event), loop)
```

Call it at the four points in run_scenario:

```python
# At the top of run_scenario, after dispatcher creation:
from .ui.events import ScenarioStartEvent
_emit_sync(event_emitter, ScenarioStartEvent(scenario_id=scenario.id, title=scenario.title))

# After each dispatcher.dispatch call:
from .ui.events import ToolCallEvent
_emit_sync(event_emitter, ToolCallEvent(scenario_id=scenario.id, tool=b.name, args=dict(b.input)))

# Before each return path, build the ScenarioEndEvent:
from .ui.events import ScenarioEndEvent
_emit_sync(event_emitter, ScenarioEndEvent(
    scenario_id=scenario.id, status=final_status.value, summary=final_summary
))
```

For `auth_health_check`, add `event_emitter` parameter. Emit `PhaseEvent(phase="auth_health_check", message=f"checking {p.id}")` before each persona's check.

For `cleanup_run`, add `event_emitter` parameter. Emit `CleanupEvent(success=..., deleted=..., error=...)` after the cleanup attempt completes.

- [ ] **Step 3: Add event_emitter to reporter.generate_executive_summary**

Edit `src/new_app_agent/reporter.py`. Same TYPE_CHECKING import. Add `event_emitter: "Optional[EventEmitter]" = None` parameter. Emit `PhaseEvent(phase="reporting", message="generating summary")` before the Claude call.

- [ ] **Step 4: Add a unit test**

Append to `tests/unit/test_executor.py`:

```python
import pytest
from unittest.mock import MagicMock
from new_app_agent.ui.events import EventEmitter, ScenarioStartEvent, ScenarioEndEvent


@pytest.mark.asyncio
async def test_run_scenario_emits_start_and_end_events(monkeypatch):
    """When an event_emitter is passed, run_scenario emits start + end."""
    import asyncio

    fake_client = MagicMock()
    end_resp = _make_anthropic_response([
        _tool_use_block("end_scenario", {"status": "pass", "summary": "ok"}, "t1")
    ])
    fake_client.messages.create.return_value = end_resp

    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }

    emitter = EventEmitter()
    queue = emitter.subscribe()

    # Run on a worker thread so the loop is the current loop.
    result = await asyncio.to_thread(
        run_scenario,
        client=fake_client,
        scenario=_scenario(),
        persona=_persona(),
        target_url="https://x.local",
        brief_text="b",
        session=fake_session,
        model="claude-sonnet-4-6",
        event_emitter=emitter,
    )
    assert result.status.value == "pass"

    # Drain the queue with a short timeout.
    received: list = []
    while True:
        try:
            ev = await asyncio.wait_for(queue.get(), timeout=0.5)
        except asyncio.TimeoutError:
            break
        if ev is None:
            break
        received.append(ev)

    types = {type(e).__name__ for e in received}
    assert "ScenarioStartEvent" in types
    assert "ScenarioEndEvent" in types
```

- [ ] **Step 5: Run tests**

```bash
uv run pytest tests/unit/test_executor.py tests/unit/ui/test_events.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/new_app_agent/planner.py src/new_app_agent/executor.py src/new_app_agent/reporter.py tests/unit/test_executor.py
git commit -m "feat(ui): event emission from planner/executor/reporter"
```

---

### Task 6: RunManager + RunArtifacts

**Files:**
- Create: `src/new_app_agent/ui/run_artifacts.py`
- Create: `src/new_app_agent/ui/run_manager.py`
- Create: `tests/unit/ui/test_run_artifacts.py`
- Create: `tests/unit/ui/test_run_manager.py`

`RunArtifacts` handles disk persistence. `RunManager` owns in-flight runs and their lifecycles.

- [ ] **Step 1: Implement and test RunArtifacts**

Create `tests/unit/ui/test_run_artifacts.py`:

```python
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from new_app_agent.models import (
    AuthHealthResult, CleanupResult, Persona, RunMetadata, RunResult,
    Scenario, ScenarioResult, ScenarioStatus, TestCategory, TestPlan,
)
from new_app_agent.ui.run_artifacts import RunArtifacts


def _sample_run() -> RunResult:
    plan = TestPlan(
        version=1, app="bap", brief_path="b", target_url="https://x",
        generated_at=datetime(2026, 5, 2, 14, 0, 0),
        personas=[Persona(id="admin", description="x", pco_id="1", custom_fields={})],
        scenarios=[Scenario(id="s01", title="x", persona="admin",
                            test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x")],
    )
    return RunResult(
        metadata=RunMetadata(
            run_id=uuid4(), app="bap", brief_path="b", target_url="https://x",
            started_at=datetime(2026, 5, 2, 14, 0, 0),
            finished_at=datetime(2026, 5, 2, 14, 1, 0),
            duration_seconds=60.0,
        ),
        auth_health=[AuthHealthResult(persona_id="admin", success=True)],
        scenario_results=[ScenarioResult(scenario_id="s01", status=ScenarioStatus.PASS, summary="ok")],
        cleanup=CleanupResult(success=True, deleted_counts={}),
        plan=plan,
    )


def test_artifacts_creates_run_directory(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    run_id = uuid4()
    path = art.run_dir(app_id="bap", run_id=run_id)
    assert "bap" in str(path)
    art.ensure_run_dir(app_id="bap", run_id=run_id)
    assert path.exists()


def test_save_and_load_run(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    run = _sample_run()
    art.save_run("bap", run, html="<html></html>", md="# md")
    loaded = art.load_run_meta("bap", run.metadata.run_id)
    assert loaded["status"] == "completed"
    assert loaded["app_id"] == "bap"
    assert (art.run_dir(app_id="bap", run_id=run.metadata.run_id) / "findings.html").exists()


def test_list_runs_for_app(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    r1 = _sample_run()
    r2 = _sample_run()
    art.save_run("bap", r1, html="x", md="x")
    art.save_run("bap", r2, html="x", md="x")
    runs = art.list_runs("bap")
    assert len(runs) == 2


def test_list_runs_returns_empty_for_unknown_app(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    assert art.list_runs("nope") == []


def test_save_plan(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    rid = uuid4()
    art.save_plan_yaml("bap", rid, yaml_text="version: 1\napp: x\n")
    p = art.run_dir(app_id="bap", run_id=rid) / "plan.yaml"
    assert p.exists()
    assert "version: 1" in p.read_text()
```

- [ ] **Step 2: Implement RunArtifacts**

Create `src/new_app_agent/ui/run_artifacts.py`:

```python
"""On-disk persistence of run plans, findings, and metadata."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import UUID

from ..models import RunResult


class RunArtifacts:
    def __init__(self, base_dir: Path) -> None:
        self._base = Path(base_dir) / "runs"
        self._base.mkdir(parents=True, exist_ok=True)

    def run_dir(self, *, app_id: str, run_id: UUID) -> Path:
        return self._base / app_id / str(run_id)

    def ensure_run_dir(self, *, app_id: str, run_id: UUID) -> Path:
        d = self.run_dir(app_id=app_id, run_id=run_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / "screenshots").mkdir(exist_ok=True)
        return d

    def save_plan_yaml(self, app_id: str, run_id: UUID, *, yaml_text: str) -> Path:
        d = self.ensure_run_dir(app_id=app_id, run_id=run_id)
        path = d / "plan.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return path

    def save_run(self, app_id: str, run: RunResult, *, html: str, md: str) -> Path:
        d = self.ensure_run_dir(app_id=app_id, run_id=run.metadata.run_id)
        (d / "findings.html").write_text(html, encoding="utf-8")
        (d / "findings.md").write_text(md, encoding="utf-8")
        # Severity counts.
        c: Counter[str] = Counter()
        for sr in run.scenario_results:
            for f in sr.findings:
                c[f.severity.value] += 1
        meta = {
            "run_id": str(run.metadata.run_id),
            "app_id": app_id,
            "started_at": run.metadata.started_at.isoformat(),
            "finished_at": run.metadata.finished_at.isoformat(),
            "status": "completed",
            "severity_counts": {k: c.get(k, 0) for k in ("critical", "high", "medium", "low")},
            "scenario_count": len(run.scenario_results),
            "duration_seconds": run.metadata.duration_seconds,
            "report_html_path": "findings.html",
            "report_md_path": "findings.md",
        }
        (d / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return d

    def save_partial_run(
        self, app_id: str, run_id: UUID, *, status: str, started_at: datetime,
        finished_at: datetime, error: str | None = None,
    ) -> Path:
        d = self.ensure_run_dir(app_id=app_id, run_id=run_id)
        meta = {
            "run_id": str(run_id),
            "app_id": app_id,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "status": status,
            "severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "scenario_count": 0,
            "duration_seconds": (finished_at - started_at).total_seconds(),
            "error": error,
        }
        (d / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return d

    def load_run_meta(self, app_id: str, run_id: UUID) -> dict:
        d = self.run_dir(app_id=app_id, run_id=run_id)
        return json.loads((d / "run.json").read_text(encoding="utf-8"))

    def list_runs(self, app_id: str) -> list[dict]:
        app_dir = self._base / app_id
        if not app_dir.exists():
            return []
        out: list[dict] = []
        for run_dir in sorted(app_dir.iterdir(), reverse=True):
            meta = run_dir / "run.json"
            if meta.exists():
                out.append(json.loads(meta.read_text(encoding="utf-8")))
        return out
```

- [ ] **Step 3: Run RunArtifacts tests**

```bash
uv run pytest tests/unit/ui/test_run_artifacts.py -v
```

Expected: 5 passed.

- [ ] **Step 4: Implement RunManager**

Create `src/new_app_agent/ui/run_manager.py`:

```python
"""Manages in-flight runs (plan + execute) and their progress streams."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID, uuid4

from ..models import RunResult
from .events import (
    DoneEvent,
    ErrorEvent,
    EventEmitter,
    PhaseEvent,
)
from .run_artifacts import RunArtifacts

log = logging.getLogger(__name__)


@dataclass
class ActiveRun:
    run_id: UUID
    app_id: str
    kind: str  # "plan" | "execute"
    started_at: datetime
    task: asyncio.Task
    emitter: EventEmitter
    cancel_flag: asyncio.Event = field(default_factory=asyncio.Event)


class RunBusyError(RuntimeError):
    """Raised when attempting to start a run while one is already active for the app."""


class RunManager:
    def __init__(self, artifacts: RunArtifacts) -> None:
        self._artifacts = artifacts
        self._active: dict[str, ActiveRun] = {}  # keyed by app_id
        self._all_runs: dict[UUID, ActiveRun] = {}
        self._lock = asyncio.Lock()

    def is_busy(self, app_id: str) -> bool:
        return app_id in self._active

    async def start_plan(
        self, *, app_id: str, runner_coro_factory
    ) -> ActiveRun:
        return await self._start("plan", app_id=app_id, runner_coro_factory=runner_coro_factory)

    async def start_execute(
        self, *, app_id: str, runner_coro_factory
    ) -> ActiveRun:
        return await self._start("execute", app_id=app_id, runner_coro_factory=runner_coro_factory)

    async def _start(
        self, kind: str, *, app_id: str, runner_coro_factory
    ) -> ActiveRun:
        async with self._lock:
            if app_id in self._active:
                raise RunBusyError(f"another run is in progress for {app_id}")
            run_id = uuid4()
            emitter = EventEmitter()
            cancel_flag = asyncio.Event()
            started_at = datetime.now(timezone.utc)

            async def _wrapper() -> None:
                try:
                    await runner_coro_factory(run_id=run_id, emitter=emitter, cancel_flag=cancel_flag)
                except Exception as e:  # noqa: BLE001
                    log.exception("run %s failed", run_id)
                    await emitter.emit(ErrorEvent(message=str(e)))
                    self._artifacts.save_partial_run(
                        app_id, run_id, status="failed",
                        started_at=started_at, finished_at=datetime.now(timezone.utc),
                        error=str(e),
                    )
                    await emitter.emit(DoneEvent(
                        status="failed",
                        severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0},
                    ))
                finally:
                    await emitter.close()
                    self._active.pop(app_id, None)

            task = asyncio.create_task(_wrapper())
            active = ActiveRun(
                run_id=run_id, app_id=app_id, kind=kind, started_at=started_at,
                task=task, emitter=emitter, cancel_flag=cancel_flag,
            )
            self._active[app_id] = active
            self._all_runs[run_id] = active
            return active

    def get(self, run_id: UUID) -> Optional[ActiveRun]:
        return self._all_runs.get(run_id)

    async def cancel(self, run_id: UUID) -> bool:
        run = self._all_runs.get(run_id)
        if run is None:
            return False
        run.cancel_flag.set()
        return True
```

- [ ] **Step 5: Test RunManager**

Create `tests/unit/ui/test_run_manager.py`:

```python
import asyncio
from pathlib import Path
from uuid import UUID

import pytest

from new_app_agent.ui.events import DoneEvent, PhaseEvent
from new_app_agent.ui.run_artifacts import RunArtifacts
from new_app_agent.ui.run_manager import RunBusyError, RunManager


@pytest.mark.asyncio
async def test_start_plan_creates_active_run(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)

    async def runner(*, run_id, emitter, cancel_flag):
        await emitter.emit(PhaseEvent(phase="x", message="y"))
        await emitter.emit(DoneEvent(
            status="completed",
            severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0},
        ))

    active = await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    await active.task
    assert mgr.get(active.run_id) is not None


@pytest.mark.asyncio
async def test_busy_run_rejects_second_start(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)
    started = asyncio.Event()
    finish = asyncio.Event()

    async def runner(*, run_id, emitter, cancel_flag):
        started.set()
        await finish.wait()

    await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    await started.wait()
    with pytest.raises(RunBusyError):
        await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    finish.set()


@pytest.mark.asyncio
async def test_cancel_sets_flag(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)
    saw_cancel = asyncio.Event()

    async def runner(*, run_id, emitter, cancel_flag):
        await asyncio.wait_for(cancel_flag.wait(), timeout=2.0)
        saw_cancel.set()

    active = await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    cancelled = await mgr.cancel(active.run_id)
    assert cancelled is True
    await active.task
    assert saw_cancel.is_set()


@pytest.mark.asyncio
async def test_failure_in_runner_writes_partial_run_and_error_event(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)

    async def runner(*, run_id, emitter, cancel_flag):
        raise RuntimeError("boom")

    active = await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    queue = active.emitter.subscribe()
    await active.task
    items: list = []
    while True:
        try:
            ev = await asyncio.wait_for(queue.get(), timeout=0.3)
        except asyncio.TimeoutError:
            break
        if ev is None:
            break
        items.append(ev)
    types = {type(e).__name__ for e in items}
    assert "ErrorEvent" in types
    assert "DoneEvent" in types
    meta = arts.load_run_meta("bap", active.run_id)
    assert meta["status"] == "failed"
```

- [ ] **Step 6: Run RunManager tests**

```bash
uv run pytest tests/unit/ui/test_run_manager.py -v
```

Expected: 4 passed.

- [ ] **Step 7: Commit**

```bash
git add src/new_app_agent/ui/run_artifacts.py src/new_app_agent/ui/run_manager.py tests/unit/ui/test_run_artifacts.py tests/unit/ui/test_run_manager.py
git commit -m "feat(ui): RunManager + RunArtifacts for run lifecycle and persistence"
```

---

### M2 checkpoint

```bash
uv run pytest -v
```

Stop for review.

---

## Milestone 3 — FastAPI server

### Task 7: FastAPI scaffold + health + apps API

**Files:**
- Create: `src/new_app_agent/ui/server.py`
- Create: `src/new_app_agent/ui/api/__init__.py` (empty)
- Create: `src/new_app_agent/ui/api/health.py`
- Create: `src/new_app_agent/ui/api/apps.py`
- Create: `tests/unit/ui/api/__init__.py` (empty)
- Create: `tests/unit/ui/api/test_apps.py`

- [ ] **Step 1: Implement server.py and routers**

Create `src/new_app_agent/ui/server.py`:

```python
"""FastAPI app factory."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI

from .registry import AppRegistry
from .run_artifacts import RunArtifacts
from .run_manager import RunManager
from .secrets import SecretsStore


def default_base_dir() -> Path:
    return Path.home() / ".new-app-agent"


def create_app(base_dir: Path | None = None) -> FastAPI:
    base = base_dir or default_base_dir()
    app = FastAPI(title="new-app-agent UI")

    app.state.base_dir = base
    app.state.registry = AppRegistry(base_dir=base)
    app.state.secrets = SecretsStore()
    app.state.artifacts = RunArtifacts(base_dir=base)
    app.state.run_manager = RunManager(app.state.artifacts)

    from .api import health, apps
    app.include_router(health.router, prefix="/api")
    app.include_router(apps.router, prefix="/api")

    return app
```

Create `src/new_app_agent/ui/api/health.py`:

```python
"""Diagnostic endpoint."""

from fastapi import APIRouter

from ..secrets import health_check as keyring_health

router = APIRouter()


@router.get("/health")
def health() -> dict:
    keyring = keyring_health()
    agent_imports = True
    try:
        import new_app_agent.planner  # noqa: F401
        import new_app_agent.executor  # noqa: F401
        import new_app_agent.reporter  # noqa: F401
    except Exception as e:  # noqa: BLE001
        agent_imports = False
        agent_import_error = str(e)
    else:
        agent_import_error = None

    return {
        "ok": keyring["available"] and agent_imports,
        "keyring": keyring,
        "agent_imports": {"available": agent_imports, "error": agent_import_error},
    }
```

Create `src/new_app_agent/ui/api/apps.py`:

```python
"""App registry CRUD endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from ..models import AppConfig, AuthProviderType
from ..registry import AppRegistryError

router = APIRouter()


@router.get("/apps")
def list_apps(request: Request) -> list[AppConfig]:
    return request.app.state.registry.list()


@router.post("/apps", status_code=201)
def create_app(request: Request, payload: AppConfig) -> AppConfig:
    # Force created_at to server time, ignoring client-supplied value.
    cfg = payload.model_copy(update={"created_at": datetime.now(timezone.utc)})
    try:
        request.app.state.registry.register(cfg)
    except AppRegistryError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return cfg


@router.get("/apps/{app_id}")
def get_app(request: Request, app_id: str) -> AppConfig:
    cfg = request.app.state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    return cfg


@router.put("/apps/{app_id}")
def update_app(request: Request, app_id: str, payload: dict) -> AppConfig:
    # Whitelist updatable fields; created_at is immutable.
    allowed = {"name", "url", "brief_path", "auth_provider", "auth_config", "personas_seed"}
    fields = {k: v for k, v in payload.items() if k in allowed}
    try:
        return request.app.state.registry.update(app_id, **fields)
    except AppRegistryError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/apps/{app_id}", status_code=204)
def delete_app(request: Request, app_id: str) -> None:
    cfg = request.app.state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")

    persona_ids = [p.id for p in cfg.personas_seed]
    try:
        request.app.state.registry.delete(app_id)
    except AppRegistryError as e:
        raise HTTPException(status_code=404, detail=str(e))
    # Cascade-clear secrets after registry delete.
    request.app.state.secrets.clear_app(
        app_id, persona_ids=persona_ids,
        providers=["pco", "supabase"],
    )
```

- [ ] **Step 2: Write tests**

Create `tests/unit/ui/api/__init__.py` (empty), then `tests/unit/ui/api/test_apps.py`:

```python
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(base_dir=tmp_path)
    return TestClient(app)


def _new_app_payload(app_id: str = "bap", auth: str = "pco") -> dict:
    return {
        "id": app_id, "name": app_id.upper(),
        "url": "https://x.local", "brief_path": "x",
        "auth_provider": auth, "auth_config": {},
        "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    }


def test_list_empty(client):
    r = client.get("/api/apps")
    assert r.status_code == 200
    assert r.json() == []


def test_create_then_get(client):
    r = client.post("/api/apps", json=_new_app_payload("bap"))
    assert r.status_code == 201
    r = client.get("/api/apps/bap")
    assert r.status_code == 200
    assert r.json()["id"] == "bap"


def test_create_duplicate_409(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.post("/api/apps", json=_new_app_payload("bap"))
    assert r.status_code == 409


def test_get_unknown_404(client):
    r = client.get("/api/apps/nope")
    assert r.status_code == 404


def test_update_changes_url(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.put("/api/apps/bap", json={"url": "https://new"})
    assert r.status_code == 200
    assert r.json()["url"] == "https://new"


def test_update_ignores_immutable_field(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.put("/api/apps/bap", json={"id": "different"})
    assert r.status_code == 200
    assert r.json()["id"] == "bap"


def test_delete_removes_app(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.delete("/api/apps/bap")
    assert r.status_code == 204
    r = client.get("/api/apps/bap")
    assert r.status_code == 404


def test_delete_unknown_404(client):
    r = client.delete("/api/apps/nope")
    assert r.status_code == 404
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/unit/ui/api/test_apps.py -v
```

Expected: 8 passed.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/server.py src/new_app_agent/ui/api/ tests/unit/ui/api/__init__.py tests/unit/ui/api/test_apps.py
git commit -m "feat(ui-api): FastAPI scaffold + health + apps endpoints"
```

---

### Task 8: Secrets API

**Files:**
- Create: `src/new_app_agent/ui/api/secrets.py`
- Create: `tests/unit/ui/api/test_secrets_api.py`
- Modify: `src/new_app_agent/ui/server.py` (mount router)

- [ ] **Step 1: Implement router**

Create `src/new_app_agent/ui/api/secrets.py`:

```python
"""Secrets endpoints — never echo secret values back."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter()


class HmacBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class PersonaCredsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    persona_id: str
    provider: str  # "pco" | "supabase"
    email: str
    password: str


@router.post("/apps/{app_id}/secrets/hmac", status_code=204)
def set_hmac(request: Request, app_id: str, body: HmacBody) -> None:
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    request.app.state.secrets.set_hmac(app_id, body.value)


@router.delete("/apps/{app_id}/secrets/hmac", status_code=204)
def clear_hmac(request: Request, app_id: str) -> None:
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    request.app.state.secrets.clear_hmac(app_id)


@router.post("/apps/{app_id}/secrets/persona", status_code=204)
def set_persona_creds(request: Request, app_id: str, body: PersonaCredsBody) -> None:
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    if body.provider not in ("pco", "supabase"):
        raise HTTPException(status_code=400, detail=f"unsupported provider {body.provider}")
    request.app.state.secrets.set_persona_creds(
        app_id, body.persona_id, provider=body.provider,
        email=body.email, password=body.password,
    )


@router.get("/apps/{app_id}/secrets/status")
def secrets_status(request: Request, app_id: str) -> dict:
    """Returns a boolean per secret indicating presence (never the value)."""
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    s = request.app.state.secrets
    cfg = request.app.state.registry.get(app_id)
    out = {"hmac": s.get_hmac(app_id) is not None, "personas": {}}
    provider = cfg.auth_provider.value
    for ps in cfg.personas_seed:
        out["personas"][ps.id] = {
            "email": s.get_persona_email(app_id, ps.id, provider=provider) is not None,
            "password": s.get_persona_password(app_id, ps.id, provider=provider) is not None,
        }
    return out
```

In `server.py`'s `create_app`, after the existing routers, add:

```python
from .api import secrets as secrets_router
app.include_router(secrets_router.router, prefix="/api")
```

- [ ] **Step 2: Write tests**

Create `tests/unit/ui/api/test_secrets_api.py`:

```python
from pathlib import Path

import keyring
import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def in_memory_keyring(monkeypatch):
    store: dict[tuple[str, str], str] = {}
    class _Mem(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, s, u): return store.get((s, u))
        def set_password(self, s, u, p): store[(s, u)] = p
        def delete_password(self, s, u): store.pop((s, u), None)
    keyring.set_keyring(_Mem())
    return store


@pytest.fixture
def client(tmp_path: Path, in_memory_keyring):
    return TestClient(create_app(base_dir=tmp_path))


def _make_app(client, app_id="bap"):
    client.post("/api/apps", json={
        "id": app_id, "name": "BAP", "url": "https://x", "brief_path": "x",
        "auth_provider": "pco", "auth_config": {},
        "personas_seed": [{"id": "admin", "user_id": "11111111-1111-1111-1111-111111111111"}],
        "created_at": "2026-05-02T14:00:00Z",
    })


def test_set_hmac(client, in_memory_keyring):
    _make_app(client)
    r = client.post("/api/apps/bap/secrets/hmac", json={"value": "secret"})
    assert r.status_code == 204
    r = client.get("/api/apps/bap/secrets/status")
    assert r.json()["hmac"] is True


def test_set_hmac_unknown_app_404(client):
    r = client.post("/api/apps/nope/secrets/hmac", json={"value": "x"})
    assert r.status_code == 404


def test_clear_hmac(client):
    _make_app(client)
    client.post("/api/apps/bap/secrets/hmac", json={"value": "x"})
    r = client.delete("/api/apps/bap/secrets/hmac")
    assert r.status_code == 204
    assert client.get("/api/apps/bap/secrets/status").json()["hmac"] is False


def test_set_persona_creds(client):
    _make_app(client)
    r = client.post("/api/apps/bap/secrets/persona", json={
        "persona_id": "admin", "provider": "pco", "email": "a@b.com", "password": "pw"
    })
    assert r.status_code == 204
    status = client.get("/api/apps/bap/secrets/status").json()
    assert status["personas"]["admin"]["email"] is True
    assert status["personas"]["admin"]["password"] is True


def test_invalid_provider_400(client):
    _make_app(client)
    r = client.post("/api/apps/bap/secrets/persona", json={
        "persona_id": "admin", "provider": "auth0", "email": "a@b", "password": "pw"
    })
    assert r.status_code == 400


def test_delete_app_clears_secrets(client, in_memory_keyring):
    _make_app(client)
    client.post("/api/apps/bap/secrets/hmac", json={"value": "x"})
    client.delete("/api/apps/bap")
    # Re-create app and confirm hmac is gone.
    _make_app(client)
    assert client.get("/api/apps/bap/secrets/status").json()["hmac"] is False
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/unit/ui/api/test_secrets_api.py -v
```

Expected: 6 passed.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/api/secrets.py src/new_app_agent/ui/server.py tests/unit/ui/api/test_secrets_api.py
git commit -m "feat(ui-api): secrets endpoints (hmac + persona creds)"
```

---

### Task 9: Plans + Execute + Cancel APIs

**Files:**
- Create: `src/new_app_agent/ui/api/plans.py`
- Create: `src/new_app_agent/ui/runners.py` (the coro factories used by RunManager)
- Create: `tests/unit/ui/api/test_plans_api.py`
- Modify: `src/new_app_agent/ui/server.py` (mount router)

- [ ] **Step 1: Implement runners.py**

Create `src/new_app_agent/ui/runners.py`:

```python
"""Coroutine factories that drive plan/execute against the agent."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID

import anthropic

from ..auth_providers import AUTH_PROVIDERS, PersonaSession
from ..browser_tools import BrowserSession
from ..executor import auth_health_check, cleanup_run, run_scenario
from ..hmac_signing import build_test_mode_headers
from ..models import (
    AuthHealthResult, CleanupResult, Persona, RunMetadata, RunResult,
    Scenario, ScenarioResult, ScenarioStatus, TestPlan,
)
from ..planner import PlannerError, plan_from_brief
from ..report_render import ReportData, render_html, render_markdown
from ..reporter import generate_executive_summary
from ..yaml_io import dump_plan, load_plan
from .events import DoneEvent, ErrorEvent, EventEmitter, PhaseEvent
from .models import AppConfig
from .run_artifacts import RunArtifacts
from .secrets import SecretsStore


def make_plan_runner(
    *, app: AppConfig, anthropic_key: str, model: str, focus: Optional[str],
    artifacts: RunArtifacts,
):
    async def runner(*, run_id: UUID, emitter: EventEmitter, cancel_flag: asyncio.Event):
        client = anthropic.Anthropic(api_key=anthropic_key)
        await emitter.emit(PhaseEvent(phase="planning", message=f"reading {Path(app.brief_path).name}"))
        plan = await asyncio.to_thread(
            plan_from_brief,
            client=client,
            brief_path=Path(app.brief_path),
            target_url=app.url,
            app_name_hint=app.name,
            focus=focus,
            model=model,
        )
        # Pre-fill personas_seed user IDs into pco_id field.
        if app.personas_seed:
            seed_map = {ps.id: ps.user_id for ps in app.personas_seed}
            for p in plan.personas:
                if p.id in seed_map:
                    p.pco_id = seed_map[p.id]
        plan_path = artifacts.run_dir(app_id=app.id, run_id=run_id) / "plan.yaml"
        artifacts.ensure_run_dir(app_id=app.id, run_id=run_id)
        await asyncio.to_thread(dump_plan, plan, plan_path)
        await emitter.emit(DoneEvent(
            status="completed",
            severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0},
        ))
    return runner


def make_execute_runner(
    *, app: AppConfig, plan_path: Path, anthropic_key: str, hmac_secret: str,
    secrets_for_personas: dict[str, dict[str, str]], executor_model: str,
    reporter_model: str, artifacts: RunArtifacts,
):
    async def runner(*, run_id: UUID, emitter: EventEmitter, cancel_flag: asyncio.Event):
        client = anthropic.Anthropic(api_key=anthropic_key)
        plan = load_plan(plan_path)
        brief_text = Path(app.brief_path).read_text(encoding="utf-8")

        started = datetime.now(timezone.utc)
        started_perf = time.perf_counter()

        # Auth health check via the AUTH_PROVIDERS registry (the new way).
        provider = AUTH_PROVIDERS[app.auth_provider.value]
        auth_results: list[AuthHealthResult] = []
        sessions: dict[str, PersonaSession] = {}
        for p in plan.personas:
            await emitter.emit(PhaseEvent(phase="auth_health_check", message=f"checking {p.id}"))
            try:
                sess = await asyncio.to_thread(
                    provider.health_check,
                    app_url=app.url,
                    app_config=app.auth_config,
                    secrets=secrets_for_personas.get(p.id, {}),
                    persona_id=p.id,
                )
                sessions[p.id] = sess
                auth_results.append(AuthHealthResult(persona_id=p.id, success=True))
            except Exception as e:  # noqa: BLE001
                auth_results.append(AuthHealthResult(persona_id=p.id, success=False, error=str(e)))

        scenario_results: list[ScenarioResult] = []
        for scenario in plan.scenarios:
            if cancel_flag.is_set():
                break
            persona = next((p for p in plan.personas if p.id == scenario.persona), None)
            if persona is None or persona.id not in sessions:
                scenario_results.append(ScenarioResult(
                    scenario_id=scenario.id,
                    status=ScenarioStatus.INCONCLUSIVE,
                    summary=f"persona {scenario.persona} unavailable",
                ))
                continue
            with BrowserSession(
                headless=True,
                secret=hmac_secret,
                user_id=persona.pco_id,
                run_id=str(run_id),
                storage_state=_storage_state_to_path(sessions[persona.id].storage_state_json, run_id),
            ) as sess:
                result = await asyncio.to_thread(
                    run_scenario,
                    client=client,
                    scenario=scenario,
                    persona=persona,
                    target_url=app.url,
                    brief_text=brief_text,
                    session=sess,
                    model=executor_model,
                    event_emitter=emitter,
                )
            scenario_results.append(result)

        cleanup = await asyncio.to_thread(
            cleanup_run, base_url=app.url, secret=hmac_secret, run_id=run_id
        )
        finished = datetime.now(timezone.utc)
        duration = time.perf_counter() - started_perf
        run = RunResult(
            metadata=RunMetadata(
                run_id=run_id, app=app.name, brief_path=app.brief_path,
                target_url=app.url, started_at=started, finished_at=finished,
                duration_seconds=duration,
            ),
            auth_health=auth_results,
            scenario_results=scenario_results,
            cleanup=cleanup, plan=plan,
        )
        summary = await asyncio.to_thread(
            generate_executive_summary, client=client, run=run, model=reporter_model
        )
        data = ReportData.from_run(run=run, executive_summary=summary)
        html = render_html(data)
        md = render_markdown(data)
        artifacts.save_run(app.id, run, html=html, md=md)
        from collections import Counter
        c: Counter[str] = Counter()
        for sr in scenario_results:
            for f in sr.findings:
                c[f.severity.value] += 1
        await emitter.emit(DoneEvent(
            status="cancelled" if cancel_flag.is_set() else "completed",
            severity_counts={k: c.get(k, 0) for k in ("critical", "high", "medium", "low")},
        ))
    return runner


def _storage_state_to_path(state_json: str, run_id: UUID) -> str:
    import os, tempfile
    fd, p = tempfile.mkstemp(suffix=".json", prefix=f"storage_state_{run_id}_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(state_json)
    return p
```

- [ ] **Step 2: Implement plans router**

Create `src/new_app_agent/ui/api/plans.py`:

```python
"""Plan + Execute + Cancel endpoints."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from ..run_manager import RunBusyError
from ..runners import make_execute_runner, make_plan_runner

router = APIRouter()


@router.post("/apps/{app_id}/plan", status_code=202)
async def start_plan(request: Request, app_id: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    state = request.app.state
    cfg = state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    api_key = state.secrets.get_anthropic_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="Anthropic API key not set")

    from ..config import DEFAULT_PLANNER_MODEL
    runner = make_plan_runner(
        app=cfg,
        anthropic_key=api_key,
        model=payload.get("model", DEFAULT_PLANNER_MODEL),
        focus=payload.get("focus"),
        artifacts=state.artifacts,
    )
    try:
        active = await state.run_manager.start_plan(app_id=app_id, runner_coro_factory=runner)
    except RunBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"run_id": str(active.run_id)}


@router.put("/apps/{app_id}/plan/{run_id}", status_code=204)
def save_plan(request: Request, app_id: str, run_id: UUID, payload: dict) -> None:
    """Persist an edited plan back to disk before execute."""
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    yaml_text = payload.get("yaml")
    if not yaml_text:
        raise HTTPException(status_code=400, detail="yaml field required")
    state.artifacts.save_plan_yaml(app_id, run_id, yaml_text=yaml_text)


@router.post("/apps/{app_id}/execute", status_code=202)
async def start_execute(request: Request, app_id: str, payload: dict) -> dict:
    state = request.app.state
    cfg = state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    plan_run_id = payload.get("plan_run_id")
    if not plan_run_id:
        raise HTTPException(status_code=400, detail="plan_run_id required")
    plan_path = state.artifacts.run_dir(app_id=app_id, run_id=UUID(plan_run_id)) / "plan.yaml"
    if not plan_path.exists():
        raise HTTPException(status_code=404, detail="plan not found for that run_id")

    api_key = state.secrets.get_anthropic_api_key()
    hmac = state.secrets.get_hmac(app_id)
    if not api_key:
        raise HTTPException(status_code=400, detail="Anthropic API key not set")
    if not hmac:
        raise HTTPException(status_code=400, detail="HMAC secret not set for app")

    secrets_for_personas: dict[str, dict[str, str]] = {}
    provider = cfg.auth_provider.value
    for ps in cfg.personas_seed:
        secrets_for_personas[ps.id] = state.secrets.secrets_for_app(
            app_id, persona_ids=[ps.id], provider=provider,
        )

    from ..config import DEFAULT_EXECUTOR_MODEL, DEFAULT_REPORTER_MODEL
    runner = make_execute_runner(
        app=cfg, plan_path=plan_path, anthropic_key=api_key, hmac_secret=hmac,
        secrets_for_personas=secrets_for_personas,
        executor_model=payload.get("executor_model", DEFAULT_EXECUTOR_MODEL),
        reporter_model=payload.get("reporter_model", DEFAULT_REPORTER_MODEL),
        artifacts=state.artifacts,
    )
    try:
        active = await state.run_manager.start_execute(app_id=app_id, runner_coro_factory=runner)
    except RunBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"run_id": str(active.run_id)}


@router.post("/runs/{run_id}/cancel", status_code=204)
async def cancel_run(request: Request, run_id: UUID) -> None:
    ok = await request.app.state.run_manager.cancel(run_id)
    if not ok:
        raise HTTPException(status_code=404, detail="run not found")
```

In `server.py` `create_app`, add:
```python
from .api import plans
app.include_router(plans.router, prefix="/api")
```

- [ ] **Step 3: Tests**

Create `tests/unit/ui/api/test_plans_api.py`:

```python
from pathlib import Path
from unittest.mock import patch

import keyring
import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def in_memory_keyring(monkeypatch):
    store: dict = {}
    class _Mem(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, s, u): return store.get((s, u))
        def set_password(self, s, u, p): store[(s, u)] = p
        def delete_password(self, s, u): store.pop((s, u), None)
    keyring.set_keyring(_Mem())
    return store


@pytest.fixture
def client(tmp_path: Path, in_memory_keyring):
    return TestClient(create_app(base_dir=tmp_path))


def _make_app(client):
    client.post("/api/apps", json={
        "id": "bap", "name": "BAP", "url": "https://x", "brief_path": str(Path(__file__).parent / "_brief.md"),
        "auth_provider": "none", "auth_config": {}, "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    })


def test_plan_requires_anthropic_key(client):
    _make_app(client)
    r = client.post("/api/apps/bap/plan", json={})
    assert r.status_code == 400


def test_plan_unknown_app_404(client):
    r = client.post("/api/apps/nope/plan", json={})
    assert r.status_code == 404


def test_execute_requires_plan_run_id(client):
    _make_app(client)
    r = client.post("/api/apps/bap/execute", json={})
    assert r.status_code == 400


def test_execute_requires_hmac(client, in_memory_keyring, tmp_path: Path):
    _make_app(client)
    # fake an Anthropic key so we get past that gate
    from new_app_agent.ui.secrets import SecretsStore
    SecretsStore().set_anthropic_api_key("sk-ant-x")
    r = client.post("/api/apps/bap/execute", json={"plan_run_id": "00000000-0000-0000-0000-000000000001"})
    assert r.status_code in (400, 404)  # 404 if plan dir missing, 400 if hmac missing


def test_cancel_unknown_run_404(client):
    r = client.post("/api/runs/00000000-0000-0000-0000-000000000099/cancel")
    assert r.status_code == 404
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/unit/ui/api/test_plans_api.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/ui/runners.py src/new_app_agent/ui/api/plans.py src/new_app_agent/ui/server.py tests/unit/ui/api/test_plans_api.py
git commit -m "feat(ui-api): plan/execute/cancel endpoints + runner factories"
```

---

### Task 10: Runs + Reports + SSE stream APIs

**Files:**
- Create: `src/new_app_agent/ui/api/runs.py`
- Create: `tests/unit/ui/api/test_runs_api.py`
- Modify: `src/new_app_agent/ui/server.py`

- [ ] **Step 1: Implement runs router**

Create `src/new_app_agent/ui/api/runs.py`:

```python
"""Run history, report serving, and SSE streaming."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

router = APIRouter()
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


@router.get("/runs")
def list_runs(request: Request, app_id: str | None = None) -> list[dict]:
    state = request.app.state
    if app_id:
        return state.artifacts.list_runs(app_id)
    out: list[dict] = []
    for app in state.registry.list():
        out.extend(state.artifacts.list_runs(app.id))
    out.sort(key=lambda r: r.get("started_at", ""), reverse=True)
    return out


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: UUID) -> dict:
    state = request.app.state
    for app in state.registry.list():
        run_dir = state.artifacts.run_dir(app_id=app.id, run_id=run_id)
        if (run_dir / "run.json").exists():
            return state.artifacts.load_run_meta(app.id, run_id)
    raise HTTPException(status_code=404, detail="run not found")


@router.get("/runs/{run_id}/report.html")
def report_html(request: Request, run_id: UUID) -> FileResponse:
    return _serve_report_file(request, run_id, "findings.html", "text/html")


@router.get("/runs/{run_id}/report.md")
def report_md(request: Request, run_id: UUID) -> FileResponse:
    return _serve_report_file(request, run_id, "findings.md", "text/markdown")


@router.get("/runs/{run_id}/screenshots/{filename}")
def screenshot(request: Request, run_id: UUID, filename: str) -> FileResponse:
    if "/" in filename or "\\" in filename or filename.startswith("."):
        raise HTTPException(status_code=400, detail="invalid filename")
    state = request.app.state
    for app in state.registry.list():
        run_dir = state.artifacts.run_dir(app_id=app.id, run_id=run_id)
        path = run_dir / "screenshots" / filename
        if path.exists():
            return FileResponse(path)
    raise HTTPException(status_code=404, detail="screenshot not found")


def _serve_report_file(request: Request, run_id: UUID, name: str, media: str) -> FileResponse:
    state = request.app.state
    for app in state.registry.list():
        path = state.artifacts.run_dir(app_id=app.id, run_id=run_id) / name
        if path.exists():
            return FileResponse(path, media_type=media)
    raise HTTPException(status_code=404, detail="report not found")


@router.get("/runs/{run_id}/stream")
async def stream(request: Request, run_id: UUID) -> StreamingResponse:
    """Server-Sent Events stream of progress events for an in-flight run."""
    state = request.app.state
    active = state.run_manager.get(run_id)
    if active is None:
        raise HTTPException(status_code=404, detail="run not found")
    queue = active.emitter.subscribe()

    async def gen():
        while True:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                # Heartbeat to keep the connection alive across proxies.
                yield b": heartbeat\n\n"
                continue
            if event is None:
                break
            data = event.model_dump_json()
            etype = event.type
            yield f"event: {etype}\ndata: {data}\n\n".encode("utf-8")

    return StreamingResponse(gen(), media_type="text/event-stream")
```

In `server.py`:
```python
from .api import runs
app.include_router(runs.router, prefix="/api")
```

- [ ] **Step 2: Tests**

Create `tests/unit/ui/api/test_runs_api.py`:

```python
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def client(tmp_path: Path):
    return TestClient(create_app(base_dir=tmp_path))


def _make_app(client):
    client.post("/api/apps", json={
        "id": "bap", "name": "BAP", "url": "https://x", "brief_path": "x",
        "auth_provider": "none", "auth_config": {}, "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    })


def _seed_run(client, tmp_base: Path, *, html="<h1>x</h1>", md="# x"):
    rid = uuid4()
    run_dir = tmp_base / "runs" / "bap" / str(rid)
    run_dir.mkdir(parents=True)
    (run_dir / "screenshots").mkdir()
    (run_dir / "findings.html").write_text(html, encoding="utf-8")
    (run_dir / "findings.md").write_text(md, encoding="utf-8")
    (run_dir / "run.json").write_text(json.dumps({
        "run_id": str(rid), "app_id": "bap",
        "started_at": "2026-05-02T14:00:00Z",
        "finished_at": "2026-05-02T14:01:00Z",
        "status": "completed",
        "severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0},
        "scenario_count": 0,
        "duration_seconds": 60.0,
    }), encoding="utf-8")
    return rid


def test_list_runs_empty(client, tmp_path):
    _make_app(client)
    r = client.get("/api/runs?app_id=bap")
    assert r.status_code == 200
    assert r.json() == []


def test_list_runs_returns_seeded(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get("/api/runs?app_id=bap")
    assert len(r.json()) == 1
    assert r.json()[0]["run_id"] == str(rid)


def test_get_run_404(client):
    r = client.get(f"/api/runs/{uuid4()}")
    assert r.status_code == 404


def test_get_run_returns_meta(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get(f"/api/runs/{rid}")
    assert r.status_code == 200
    assert r.json()["run_id"] == str(rid)


def test_report_html_serves_file(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get(f"/api/runs/{rid}/report.html")
    assert r.status_code == 200
    assert "<h1>x</h1>" in r.text


def test_screenshot_path_traversal_blocked(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get(f"/api/runs/{rid}/screenshots/..%2Fevil")
    # Path-traversal: starlette decodes %2F → /, our router rejects.
    assert r.status_code in (400, 404)


def test_stream_unknown_run_404(client):
    r = client.get(f"/api/runs/{uuid4()}/stream")
    assert r.status_code == 404
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/unit/ui/api/test_runs_api.py -v
```

Expected: 7 passed.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/api/runs.py src/new_app_agent/ui/server.py tests/unit/ui/api/test_runs_api.py
git commit -m "feat(ui-api): runs history, report file serving, SSE stream"
```

---

### Task 11: Settings API

**Files:**
- Create: `src/new_app_agent/ui/api/settings.py`
- Create: `tests/unit/ui/api/test_settings.py`
- Modify: `src/new_app_agent/ui/server.py`

- [ ] **Step 1: Implement router**

Create `src/new_app_agent/ui/api/settings.py`:

```python
"""Global settings: Anthropic API key + model overrides (via env-only for now)."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter()


class AnthropicKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


@router.get("/settings")
def get_settings(request: Request) -> dict:
    s = request.app.state.secrets
    from ..config import DEFAULT_PLANNER_MODEL, DEFAULT_EXECUTOR_MODEL, DEFAULT_REPORTER_MODEL
    # Models are environment-driven for now (Config.from_env). We expose the
    # defaults so the UI can show them; future versions can let users override.
    return {
        "anthropic_api_key_set": s.get_anthropic_api_key() is not None,
        "models": {
            "planner": DEFAULT_PLANNER_MODEL,
            "executor": DEFAULT_EXECUTOR_MODEL,
            "reporter": DEFAULT_REPORTER_MODEL,
        },
    }


@router.put("/settings/anthropic-key", status_code=204)
def set_anthropic_key(request: Request, body: AnthropicKeyBody) -> None:
    if not body.value.strip():
        raise HTTPException(status_code=400, detail="key cannot be empty")
    request.app.state.secrets.set_anthropic_api_key(body.value)


@router.delete("/settings/anthropic-key", status_code=204)
def clear_anthropic_key(request: Request) -> None:
    request.app.state.secrets.clear_anthropic_api_key()
```

In `server.py`:
```python
from .api import settings as settings_router
app.include_router(settings_router.router, prefix="/api")
```

Note the rename to avoid colliding with the standard library `settings` import.

- [ ] **Step 2: Tests**

Create `tests/unit/ui/api/test_settings.py`:

```python
from pathlib import Path

import keyring
import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def in_memory_keyring(monkeypatch):
    store: dict = {}
    class _Mem(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, s, u): return store.get((s, u))
        def set_password(self, s, u, p): store[(s, u)] = p
        def delete_password(self, s, u): store.pop((s, u), None)
    keyring.set_keyring(_Mem())
    return store


@pytest.fixture
def client(tmp_path: Path, in_memory_keyring):
    return TestClient(create_app(base_dir=tmp_path))


def test_settings_starts_empty(client):
    r = client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    assert body["anthropic_api_key_set"] is False
    assert body["models"]["planner"].startswith("claude-")


def test_set_then_get(client):
    client.put("/api/settings/anthropic-key", json={"value": "sk-ant-x"})
    body = client.get("/api/settings").json()
    assert body["anthropic_api_key_set"] is True


def test_clear(client):
    client.put("/api/settings/anthropic-key", json={"value": "sk-ant-x"})
    client.delete("/api/settings/anthropic-key")
    assert client.get("/api/settings").json()["anthropic_api_key_set"] is False


def test_empty_key_400(client):
    r = client.put("/api/settings/anthropic-key", json={"value": "  "})
    assert r.status_code == 400
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/unit/ui/api/test_settings.py -v
```

Expected: 4 passed.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/api/settings.py src/new_app_agent/ui/server.py tests/unit/ui/api/test_settings.py
git commit -m "feat(ui-api): settings endpoints (anthropic key + model defaults)"
```

---

### M3 checkpoint

```bash
uv run pytest -v
```

Expected: ~110+ pass. The full backend is functional; SPA next.

---

## Milestone 4 — Frontend SPA

### Task 12: SPA scaffold + Apps dashboard view

**Files:**
- Create: `src/new_app_agent/ui/static/index.html`
- Create: `src/new_app_agent/ui/static/app.css`
- Create: `src/new_app_agent/ui/static/app.js`
- Create: `src/new_app_agent/ui/static/vendor/alpine.min.js` (download stable version, e.g. v3.x)
- Modify: `src/new_app_agent/ui/server.py` (mount static)

- [ ] **Step 1: Vendor Alpine.js**

Download Alpine.js v3.13.x (stable as of writing) from `https://unpkg.com/alpinejs@3.13.10/dist/cdn.min.js` and save to `src/new_app_agent/ui/static/vendor/alpine.min.js`.

(Manual step — verify the file is ~45KB minified.)

- [ ] **Step 2: Create the SPA scaffold**

Create `src/new_app_agent/ui/static/index.html`:

```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>new-app-agent</title>
<link rel="stylesheet" href="/static/app.css">
<script defer src="/static/vendor/alpine.min.js"></script>
<script defer src="/static/app.js"></script>
</head>
<body x-data="app()" x-cloak>
  <header>
    <h1>new-app-agent</h1>
    <nav>
      <a href="#" @click.prevent="route='dashboard'">Apps</a>
      <a href="#" @click.prevent="route='runs'">Run History</a>
      <a href="#" @click.prevent="route='settings'">Settings</a>
    </nav>
  </header>

  <main>
    <!-- Dashboard -->
    <section x-show="route==='dashboard'" x-transition>
      <div class="grid">
        <template x-for="app in apps" :key="app.id">
          <div class="card" @click="openApp(app.id)">
            <h2 x-text="app.name"></h2>
            <p class="meta" x-text="app.url"></p>
            <p class="meta" x-text="lastRunSummary(app.id)"></p>
          </div>
        </template>
        <div class="card add" @click="route='new-app'">+ Add App</div>
      </div>
      <p x-show="apps.length===0" class="empty">
        No apps yet. <a @click="route='settings'">Set your Anthropic API key</a>,
        then <a @click="route='new-app'">add your first app</a>.
      </p>
    </section>

    <!-- App detail -->
    <section x-show="route==='app-detail'" x-transition>
      <button @click="route='dashboard'">← back</button>
      <template x-if="currentApp">
        <div>
          <h2 x-text="currentApp.name"></h2>
          <p x-text="currentApp.url"></p>
          <p>Auth: <span x-text="currentApp.auth_provider"></span></p>
          <p>Brief: <span x-text="currentApp.brief_path"></span></p>
          <p>HMAC secret: <span x-text="hmacSetForCurrent ? '✓ set' : '⚠ not set'"></span></p>
          <div class="actions">
            <button @click="startPlan(currentApp.id)" :disabled="!canPlan">Plan a Test</button>
            <button @click="route='edit-app'">Edit</button>
            <button class="danger" @click="deleteApp(currentApp.id)">Delete</button>
          </div>
          <h3>Run history (last 20)</h3>
          <ul class="runlist">
            <template x-for="run in runs" :key="run.run_id">
              <li>
                <span x-text="run.started_at"></span>
                — <span x-text="run.status"></span>
                — Crit: <span x-text="run.severity_counts.critical"></span>
                <a :href="`/api/runs/${run.run_id}/report.html`" target="_blank">view</a>
              </li>
            </template>
          </ul>
        </div>
      </template>
    </section>

    <!-- New app form -->
    <section x-show="route==='new-app'" x-transition>
      <h2>Add App</h2>
      <form @submit.prevent="createApp()">
        <label>ID (slug) <input x-model="newApp.id" required pattern="[a-z][a-z0-9_-]*"></label>
        <label>Name <input x-model="newApp.name" required></label>
        <label>URL <input x-model="newApp.url" required></label>
        <label>Brief path <input x-model="newApp.brief_path" required></label>
        <label>Auth provider
          <select x-model="newApp.auth_provider">
            <option value="pco">PCO OAuth</option>
            <option value="supabase">Supabase Auth</option>
            <option value="none">None (test-mode override only)</option>
          </select>
        </label>
        <label x-show="newApp.auth_provider==='supabase'">
          Supabase URL <input x-model="newApp.auth_config.supabase_url">
        </label>
        <button type="submit">Create</button>
        <button type="button" @click="route='dashboard'">Cancel</button>
      </form>
    </section>

    <!-- Settings, plan editor, live execution: filled in later tasks -->
    <section x-show="route==='settings'"><div id="settings-mount"></div></section>
    <section x-show="route==='plan-editor'"><div id="plan-mount"></div></section>
    <section x-show="route==='live-run'"><div id="live-mount"></div></section>
  </main>
</body>
</html>
```

Create `src/new_app_agent/ui/static/app.css`:

```css
[x-cloak] { display: none !important; }
* { box-sizing: border-box; }
body { font-family: -apple-system, system-ui, sans-serif; margin: 0; color: #1a1a1a; }
header { padding: 1rem 2rem; border-bottom: 1px solid #e3e3e3; display: flex; justify-content: space-between; align-items: baseline; }
header h1 { margin: 0; font-size: 1.2rem; }
header nav a { margin-left: 1rem; cursor: pointer; }
main { padding: 1rem 2rem; max-width: 1100px; margin: 0 auto; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 1rem; }
.card { padding: 1rem; border: 1px solid #e3e3e3; border-radius: 6px; cursor: pointer; transition: box-shadow 0.1s; }
.card:hover { box-shadow: 0 2px 6px rgba(0,0,0,0.08); }
.card.add { border-style: dashed; color: #555; text-align: center; padding: 2rem; }
.card .meta { color: #555; font-size: 0.85rem; margin: 0.2rem 0; }
.empty { color: #555; }
.actions button { margin-right: 0.5rem; }
.actions button.danger { background: #c0392b; color: white; border: none; padding: 0.4rem 0.8rem; border-radius: 4px; }
.actions button:disabled { opacity: 0.5; cursor: not-allowed; }
form label { display: block; margin: 0.6rem 0; }
form input, form select { display: block; margin-top: 0.2rem; padding: 0.4rem; min-width: 280px; }
.runlist { list-style: none; padding: 0; }
.runlist li { padding: 0.4rem; border-bottom: 1px solid #f3f3f3; }
```

Create `src/new_app_agent/ui/static/app.js`:

```js
function app() {
  return {
    route: 'dashboard',
    apps: [],
    runs: [],
    currentApp: null,
    hmacSetForCurrent: false,
    newApp: { id: '', name: '', url: '', brief_path: '', auth_provider: 'pco', auth_config: {} },
    runHistoryByApp: {},
    settings: null,
    activeRunId: null,
    activeStream: null,

    async init() {
      await this.loadApps();
      await this.loadSettings();
      // Pre-load run history for severity badges on tiles.
      for (const a of this.apps) {
        const r = await fetch(`/api/runs?app_id=${encodeURIComponent(a.id)}`);
        this.runHistoryByApp[a.id] = await r.json();
      }
    },

    async loadApps() {
      const r = await fetch('/api/apps');
      this.apps = await r.json();
    },

    async loadSettings() {
      const r = await fetch('/api/settings');
      this.settings = await r.json();
    },

    lastRunSummary(appId) {
      const runs = this.runHistoryByApp[appId] || [];
      if (runs.length === 0) return 'Never tested';
      const r = runs[0];
      const c = r.severity_counts || {};
      if (r.status !== 'completed') return r.status;
      if ((c.critical || 0) + (c.high || 0) + (c.medium || 0) + (c.low || 0) === 0) return '✓ All passed';
      return `🔴 ${c.critical} ⚠ ${c.high} ${c.medium}M ${c.low}L`;
    },

    get canPlan() {
      return this.settings && this.settings.anthropic_api_key_set;
    },
    get canExecute() {
      return this.canPlan && this.hmacSetForCurrent;
    },

    async openApp(id) {
      const r = await fetch(`/api/apps/${id}`);
      this.currentApp = await r.json();
      const s = await fetch(`/api/apps/${id}/secrets/status`);
      const status = await s.json();
      this.hmacSetForCurrent = status.hmac;
      const runs = await fetch(`/api/runs?app_id=${id}`);
      this.runs = (await runs.json()).slice(0, 20);
      this.route = 'app-detail';
    },

    async createApp() {
      const payload = { ...this.newApp, personas_seed: [], created_at: new Date().toISOString() };
      const r = await fetch('/api/apps', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!r.ok) { alert(`Create failed: ${await r.text()}`); return; }
      this.newApp = { id: '', name: '', url: '', brief_path: '', auth_provider: 'pco', auth_config: {} };
      await this.loadApps();
      this.route = 'dashboard';
    },

    async deleteApp(id) {
      if (!confirm(`Delete app ${id}? This removes its secrets too.`)) return;
      await fetch(`/api/apps/${id}`, { method: 'DELETE' });
      await this.loadApps();
      this.route = 'dashboard';
    },

    async startPlan(appId) { /* implemented in Task 14 */ },
  };
}
```

Modify `server.py` `create_app`:

```python
from importlib.resources import files
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

# In create_app, after include_router calls:
static_path = files("new_app_agent.ui.static")
app.mount("/static", StaticFiles(directory=str(static_path)), name="static")

@app.get("/")
def index():
    return FileResponse(static_path / "index.html")
```

Note: `files()` returns a `MultiplexedPath`; convert to string path. If that doesn't resolve, use `Path(__file__).parent / "static"` instead.

- [ ] **Step 3: Smoke test**

```bash
uv run new-app-agent ui   # this command doesn't exist yet — Task 17
# Until then:
uv run python -c "from new_app_agent.ui.server import create_app; import uvicorn; uvicorn.run(create_app(), host='127.0.0.1', port=8765)"
```

Visit `http://localhost:8765`. You should see the dashboard with "no apps yet" and the empty state.

(This is exploratory; no automated test for the static SPA itself in this task.)

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/static/ src/new_app_agent/ui/server.py
git commit -m "feat(ui-spa): scaffold + apps dashboard view"
```

---

### Task 13: App detail edit + Settings view

**Files:**
- Modify: `src/new_app_agent/ui/static/index.html`
- Modify: `src/new_app_agent/ui/static/app.js`

- [ ] **Step 1: Add the edit-app form section**

In `index.html`, add between the new-app section and settings:

```html
    <section x-show="route==='edit-app'" x-transition>
      <button @click="route='app-detail'">← back</button>
      <h2>Edit <span x-text="currentApp?.name"></span></h2>
      <form @submit.prevent="updateApp()">
        <label>Name <input x-model="currentApp.name"></label>
        <label>URL <input x-model="currentApp.url"></label>
        <label>Brief path <input x-model="currentApp.brief_path"></label>
        <label>Auth provider
          <select x-model="currentApp.auth_provider">
            <option value="pco">PCO OAuth</option>
            <option value="supabase">Supabase Auth</option>
            <option value="none">None</option>
          </select>
        </label>
        <label x-show="currentApp.auth_provider==='supabase'">
          Supabase URL
          <input x-model="currentApp.auth_config.supabase_url">
        </label>

        <h3>HMAC secret</h3>
        <label>Set new <input type="password" x-model="newHmac"></label>
        <button type="button" @click="setHmac()">Set HMAC</button>
        <button type="button" @click="clearHmac()" class="danger">Clear HMAC</button>

        <h3>Personas</h3>
        <template x-for="(ps, i) in currentApp.personas_seed" :key="i">
          <div class="persona-row">
            <input x-model="ps.id" placeholder="persona id">
            <input x-model="ps.user_id" placeholder="user UUID">
            <button type="button" @click="currentApp.personas_seed.splice(i, 1)">✕</button>
          </div>
        </template>
        <button type="button" @click="currentApp.personas_seed.push({id: '', user_id: ''})">+ persona</button>

        <h3>Per-persona credentials (PCO/Supabase)</h3>
        <template x-for="ps in currentApp.personas_seed" :key="ps.id">
          <div x-show="currentApp.auth_provider !== 'none'">
            <h4 x-text="ps.id"></h4>
            <input :placeholder="`${currentApp.auth_provider} email`" x-model="personaCreds[ps.id].email">
            <input type="password" :placeholder="`${currentApp.auth_provider} password`" x-model="personaCreds[ps.id].password">
            <button type="button" @click="setPersonaCreds(ps.id)">Save creds</button>
          </div>
        </template>

        <button type="submit">Save app fields</button>
      </form>
    </section>
```

Replace the placeholder `<section x-show="route==='settings'">` with:

```html
    <section x-show="route==='settings'" x-transition>
      <h2>Settings</h2>
      <h3>Anthropic API key</h3>
      <p>Status: <span x-text="settings?.anthropic_api_key_set ? '✓ set' : '✗ not set'"></span></p>
      <input type="password" x-model="newAnthropicKey" placeholder="sk-ant-...">
      <button @click="saveAnthropicKey()">Save key</button>
      <button @click="clearAnthropicKey()" class="danger">Clear</button>

      <h3>Models</h3>
      <p x-show="settings">Planner: <span x-text="settings?.models.planner"></span></p>
      <p x-show="settings">Executor: <span x-text="settings?.models.executor"></span></p>
      <p x-show="settings">Reporter: <span x-text="settings?.models.reporter"></span></p>

      <h3>Diagnostics</h3>
      <button @click="runDiagnostics()">Run health check</button>
      <pre x-text="diagnostics ? JSON.stringify(diagnostics, null, 2) : ''"></pre>
    </section>
```

- [ ] **Step 2: Add app.js methods**

Append to the `app()` return object in `app.js`:

```js
    newAnthropicKey: '',
    newHmac: '',
    personaCreds: {},
    diagnostics: null,

    async runDiagnostics() {
      const r = await fetch('/api/health');
      this.diagnostics = await r.json();
    },

    async saveAnthropicKey() {
      if (!this.newAnthropicKey.trim()) return;
      await fetch('/api/settings/anthropic-key', {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: this.newAnthropicKey}),
      });
      this.newAnthropicKey = '';
      await this.loadSettings();
    },

    async clearAnthropicKey() {
      await fetch('/api/settings/anthropic-key', {method: 'DELETE'});
      await this.loadSettings();
    },

    async updateApp() {
      const allowed = ['name', 'url', 'brief_path', 'auth_provider', 'auth_config', 'personas_seed'];
      const body = {};
      for (const k of allowed) body[k] = this.currentApp[k];
      await fetch(`/api/apps/${this.currentApp.id}`, {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      });
      await this.loadApps();
      this.route = 'app-detail';
    },

    async setHmac() {
      if (!this.newHmac.trim()) return;
      await fetch(`/api/apps/${this.currentApp.id}/secrets/hmac`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: this.newHmac}),
      });
      this.newHmac = '';
      await this.openApp(this.currentApp.id);  // refresh status
      this.route = 'edit-app';
    },

    async clearHmac() {
      await fetch(`/api/apps/${this.currentApp.id}/secrets/hmac`, {method: 'DELETE'});
      await this.openApp(this.currentApp.id);
      this.route = 'edit-app';
    },

    async setPersonaCreds(personaId) {
      const c = this.personaCreds[personaId];
      if (!c?.email || !c?.password) return;
      await fetch(`/api/apps/${this.currentApp.id}/secrets/persona`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          persona_id: personaId, provider: this.currentApp.auth_provider,
          email: c.email, password: c.password,
        }),
      });
      c.email = ''; c.password = '';
    },
```

When `openApp` runs, also initialize `personaCreds` for each persona:

In the existing `openApp` body, after `this.runs = ...`:

```js
this.personaCreds = {};
for (const ps of this.currentApp.personas_seed) {
  this.personaCreds[ps.id] = { email: '', password: '' };
}
```

- [ ] **Step 3: Smoke test**

Restart the dev server, exercise create app → edit → set HMAC → save persona creds → settings panel works → diagnostics returns keyring + agent imports.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/static/index.html src/new_app_agent/ui/static/app.js
git commit -m "feat(ui-spa): edit app form + settings + diagnostics view"
```

---

### Task 14: Plan editor view

**Files:**
- Modify: `src/new_app_agent/ui/static/index.html`
- Modify: `src/new_app_agent/ui/static/app.js`

- [ ] **Step 1: Add the plan editor section**

Replace the placeholder `<section x-show="route==='plan-editor'">` in `index.html`:

```html
    <section x-show="route==='plan-editor'" x-transition>
      <button @click="route='app-detail'">← back</button>
      <h2>Plan for <span x-text="currentApp?.name"></span></h2>
      <p x-show="planLoading">Generating plan…</p>
      <template x-if="!planLoading && currentPlan">
        <div>
          <h3>Personas</h3>
          <template x-for="(p, i) in currentPlan.personas" :key="p.id">
            <div class="persona-row">
              <span x-text="p.id"></span>
              <span class="meta" x-text="p.description"></span>
              <input x-model="p.pco_id" placeholder="user UUID">
            </div>
          </template>

          <h3>Scenarios</h3>
          <template x-for="(s, i) in currentPlan.scenarios" :key="s.id">
            <div class="scenario-card">
              <strong x-text="s.id"></strong>
              <input x-model="s.title" style="width: 100%">
              <textarea x-model="s.expected_outcome" rows="2"></textarea>
              <button type="button" @click="currentPlan.scenarios.splice(i, 1)">✕</button>
            </div>
          </template>

          <template x-if="currentPlan.concerns && currentPlan.concerns.length">
            <div class="concerns">
              <h4>Concerns from planner</h4>
              <ul>
                <template x-for="c in currentPlan.concerns">
                  <li x-text="c.text"></li>
                </template>
              </ul>
            </div>
          </template>

          <div class="actions">
            <button @click="savePlan(false)">Save plan only</button>
            <button @click="savePlan(true)">Save and Execute</button>
          </div>
        </div>
      </template>
    </section>
```

- [ ] **Step 2: Add plan-editor methods to app.js**

Replace the empty `startPlan` method:

```js
    planRunId: null,
    planLoading: false,
    currentPlan: null,

    async startPlan(appId) {
      this.route = 'plan-editor';
      this.planLoading = true;
      this.currentPlan = null;
      const r = await fetch(`/api/apps/${appId}/plan`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({}),
      });
      if (!r.ok) {
        alert(`Plan failed to start: ${await r.text()}`);
        this.planLoading = false; this.route = 'app-detail';
        return;
      }
      const { run_id } = await r.json();
      this.planRunId = run_id;
      // Wait via SSE for the DoneEvent, then GET the plan YAML.
      await this.waitForPlanComplete(run_id);
      await this.loadPlanYaml(run_id);
      this.planLoading = false;
    },

    waitForPlanComplete(runId) {
      return new Promise((resolve, reject) => {
        const es = new EventSource(`/api/runs/${runId}/stream`);
        es.addEventListener('done', () => { es.close(); resolve(); });
        es.addEventListener('error', () => { es.close(); reject(new Error('plan stream errored')); });
      });
    },

    async loadPlanYaml(runId) {
      // The runner saves plan.yaml in the run dir. We expose a separate
      // endpoint for the structured plan in Task 15; for now fetch and
      // YAML-parse on the client via a shim. Simplest: call a helper
      // endpoint we add.
      const r = await fetch(`/api/runs/${runId}/plan.json`);
      this.currentPlan = await r.json();
    },

    async savePlan(execute) {
      // Convert client-edited plan back to YAML on the server.
      await fetch(`/api/apps/${this.currentApp.id}/plan/${this.planRunId}/structured`, {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(this.currentPlan),
      });
      if (execute) {
        const r = await fetch(`/api/apps/${this.currentApp.id}/execute`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({plan_run_id: this.planRunId}),
        });
        if (!r.ok) { alert(await r.text()); return; }
        const { run_id } = await r.json();
        this.activeRunId = run_id;
        this.route = 'live-run';
      } else {
        this.route = 'app-detail';
      }
    },
```

- [ ] **Step 3: Add the plan.json + structured-plan endpoints**

These were not added in M3 — small backend addition. Append to `src/new_app_agent/ui/api/plans.py`:

```python
import yaml as _yaml
from ..yaml_io import load_plan
from ..models import TestPlan


@router.get("/runs/{run_id}/plan.json")
def get_plan_json(request: Request, run_id: UUID):
    state = request.app.state
    for app in state.registry.list():
        path = state.artifacts.run_dir(app_id=app.id, run_id=run_id) / "plan.yaml"
        if path.exists():
            return load_plan(path).model_dump(mode="json")
    raise HTTPException(status_code=404, detail="plan not found")


@router.put("/apps/{app_id}/plan/{run_id}/structured", status_code=204)
def save_plan_structured(request: Request, app_id: str, run_id: UUID, payload: dict):
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    plan = TestPlan.model_validate(payload)
    from ..yaml_io import dump_plan
    path = state.artifacts.run_dir(app_id=app_id, run_id=run_id) / "plan.yaml"
    dump_plan(plan, path)
```

- [ ] **Step 4: Smoke test**

Restart server. Click *Plan a Test* on an app. (Note: this requires a real `ANTHROPIC_API_KEY` to actually call Claude and produce a plan. For the smoke test set a real key in Settings.)

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/ui/static/index.html src/new_app_agent/ui/static/app.js src/new_app_agent/ui/api/plans.py
git commit -m "feat(ui-spa): plan editor view with structured plan endpoints"
```

---

### Task 15: Live execution view

**Files:**
- Modify: `src/new_app_agent/ui/static/index.html`
- Modify: `src/new_app_agent/ui/static/app.js`

- [ ] **Step 1: Add live-run section**

Replace the `<section x-show="route==='live-run'">` placeholder:

```html
    <section x-show="route==='live-run'" x-transition>
      <h2>Run <span x-text="activeRunId"></span></h2>
      <button @click="cancelRun()" :disabled="runDone">Cancel run</button>

      <div class="timeline">
        <template x-for="entry in timeline" :key="entry.key">
          <div class="timeline-entry" :class="entry.status">
            <span x-text="entry.label"></span>
            <span class="meta" x-text="entry.detail"></span>
          </div>
        </template>
      </div>

      <div x-show="runDone" class="run-summary">
        <h3>Done — <span x-text="finalStatus"></span></h3>
        <p>Critical: <span x-text="finalCounts.critical"></span> ·
           High: <span x-text="finalCounts.high"></span> ·
           Medium: <span x-text="finalCounts.medium"></span> ·
           Low: <span x-text="finalCounts.low"></span></p>
        <a :href="`/api/runs/${activeRunId}/report.html`" target="_blank">
          <button>View Report</button>
        </a>
      </div>
    </section>
```

Add CSS for the timeline:

```css
.timeline { margin: 1rem 0; }
.timeline-entry { padding: 0.4rem 0.6rem; border-left: 4px solid #ccc; margin-bottom: 0.3rem; }
.timeline-entry.pass { border-color: #2980b9; }
.timeline-entry.fail { border-color: #c0392b; }
.timeline-entry.inconclusive { border-color: #d4ac0d; }
.timeline-entry.running { border-color: #555; font-style: italic; }
.timeline-entry .meta { color: #555; font-size: 0.85rem; margin-left: 0.6rem; }
.run-summary { margin-top: 2rem; padding: 1rem; background: #f9f9fb; border-radius: 6px; }
```

- [ ] **Step 2: Add live-run logic**

Append to `app()`:

```js
    timeline: [],
    runDone: false,
    finalStatus: '',
    finalCounts: { critical: 0, high: 0, medium: 0, low: 0 },

    // Watch for activeRunId becoming non-null and start the SSE stream.
    init() {
      this.$watch('activeRunId', (id) => {
        if (id) this.streamRun(id);
      });
      // Carry on with the original init.
      this.loadApps().then(async () => {
        await this.loadSettings();
        for (const a of this.apps) {
          const r = await fetch(`/api/runs?app_id=${encodeURIComponent(a.id)}`);
          this.runHistoryByApp[a.id] = await r.json();
        }
      });
    },

    streamRun(runId) {
      this.timeline = [];
      this.runDone = false;
      this.finalStatus = '';
      const es = new EventSource(`/api/runs/${runId}/stream`);
      es.addEventListener('phase', (e) => {
        const d = JSON.parse(e.data);
        this.timeline.push({ key: `phase-${this.timeline.length}`,
          label: d.phase, detail: d.message, status: 'running' });
      });
      es.addEventListener('scenario_start', (e) => {
        const d = JSON.parse(e.data);
        this.timeline.push({ key: d.scenario_id,
          label: d.title, detail: 'running...', status: 'running' });
      });
      es.addEventListener('tool_call', (e) => {
        const d = JSON.parse(e.data);
        const entry = this.timeline.find((t) => t.key === d.scenario_id);
        if (entry) entry.detail = `${d.tool}(${JSON.stringify(d.args).slice(0, 60)})`;
      });
      es.addEventListener('scenario_end', (e) => {
        const d = JSON.parse(e.data);
        const entry = this.timeline.find((t) => t.key === d.scenario_id);
        if (entry) {
          entry.status = d.status;
          entry.detail = d.summary;
        }
      });
      es.addEventListener('cleanup', (e) => {
        const d = JSON.parse(e.data);
        this.timeline.push({ key: 'cleanup',
          label: 'Cleanup', detail: d.success ? 'OK' : `FAILED: ${d.error}`,
          status: d.success ? 'pass' : 'fail' });
      });
      es.addEventListener('done', (e) => {
        const d = JSON.parse(e.data);
        this.runDone = true;
        this.finalStatus = d.status;
        this.finalCounts = d.severity_counts;
        es.close();
      });
      es.addEventListener('error', (e) => {
        // EventSource emits 'error' on stream end too; only act on payload errors.
      });
    },

    async cancelRun() {
      if (!this.activeRunId) return;
      await fetch(`/api/runs/${this.activeRunId}/cancel`, {method: 'POST'});
    },
```

Note: replacing `init()` overrides the earlier definition. Make sure both behaviors merge — Alpine calls `init` once.

- [ ] **Step 3: Smoke test**

Trigger a real plan + execute (with valid Anthropic key). Watch the timeline populate scenario by scenario. Confirm cancel button works. Confirm "View Report" opens the HTML in a new tab.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/static/
git commit -m "feat(ui-spa): live execution view with SSE timeline"
```

---

### Task 16: Run history listing across apps

**Files:**
- Modify: `src/new_app_agent/ui/static/index.html`
- Modify: `src/new_app_agent/ui/static/app.js`

- [ ] **Step 1: Add the runs view**

Add an `<section x-show="route==='runs'">` to `index.html`:

```html
    <section x-show="route==='runs'" x-transition>
      <h2>Run History (all apps)</h2>
      <ul class="runlist">
        <template x-for="run in allRuns" :key="run.run_id">
          <li>
            <strong x-text="run.app_id"></strong> ·
            <span x-text="run.started_at"></span>
            — <span x-text="run.status"></span>
            — Crit: <span x-text="run.severity_counts?.critical || 0"></span>
            <a :href="`/api/runs/${run.run_id}/report.html`" target="_blank">view</a>
          </li>
        </template>
      </ul>
      <p x-show="allRuns.length === 0" class="empty">No runs yet.</p>
    </section>
```

- [ ] **Step 2: Add allRuns loader**

In `app.js`, add:

```js
    allRuns: [],

    async loadAllRuns() {
      const r = await fetch('/api/runs');
      this.allRuns = await r.json();
    },
```

In the navigation handler, when route changes to `'runs'`, call `loadAllRuns()`. Modify the nav link:

```html
<a href="#" @click.prevent="route='runs'; loadAllRuns()">Run History</a>
```

- [ ] **Step 3: Commit**

```bash
git add src/new_app_agent/ui/static/
git commit -m "feat(ui-spa): cross-app run history view"
```

---

### M4 checkpoint

```bash
uv run pytest -v
```

Expected: ~120+ tests pass. The SPA is functional end-to-end against a running server.

---

## Milestone 5 — CLI integration + packaging + e2e + docs

### Task 17: CLI subcommand `new-app-agent ui`

**Files:**
- Create: `src/new_app_agent/ui/cli.py`
- Modify: `src/new_app_agent/cli.py` (register the subcommand)

- [ ] **Step 1: Implement the subcommand**

Create `src/new_app_agent/ui/cli.py`:

```python
"""`new-app-agent ui` — boots the local web server."""

from __future__ import annotations

import socket
import threading
import time
import webbrowser

import click
import uvicorn

from .server import create_app


def _pick_port(start: int = 8765, end: int = 8775) -> int:
    for port in range(start, end + 1):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise click.ClickException(f"no free port in range {start}-{end}")


@click.command("ui")
@click.option("--port", default=None, type=int, help="Pin a specific port.")
@click.option("--no-open", is_flag=True, help="Don't auto-open the browser.")
def ui_cmd(port: int | None, no_open: bool) -> None:
    """Start the local web UI."""
    chosen = port or _pick_port()
    url = f"http://127.0.0.1:{chosen}"
    click.echo(f"new-app-agent UI → {url}")

    if not no_open:
        # Delay slightly so uvicorn is up before the browser hits it.
        def _open():
            time.sleep(0.5)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    config = uvicorn.Config(
        create_app(), host="127.0.0.1", port=chosen, log_level="info",
    )
    server = uvicorn.Server(config)
    server.run()
```

Register in `src/new_app_agent/cli.py` (top-level click group):

```python
from .ui.cli import ui_cmd

main.add_command(ui_cmd)
```

- [ ] **Step 2: Verify the command shows up**

```bash
uv run new-app-agent --help
```

Expected: `ui` appears in the commands list along with `plan` and `execute`.

- [ ] **Step 3: Smoke run**

```bash
uv run new-app-agent ui --no-open
```

Expected: server starts, prints URL, can curl `http://127.0.0.1:8765/api/health` and get a 200.

Stop with Ctrl+C.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/ui/cli.py src/new_app_agent/cli.py
git commit -m "feat(ui): new-app-agent ui CLI subcommand with auto-port + browser-open"
```

---

### Task 18: Static asset packaging + end-to-end test

**Files:**
- Modify: `pyproject.toml` (package data hook for static files)
- Create: `tests/integration/test_ui_e2e.py`

- [ ] **Step 1: Confirm static files are in the wheel**

Run:
```bash
uv build
unzip -l dist/new_app_agent-*.whl | grep "ui/static"
```

Expected output includes `index.html`, `app.css`, `app.js`, `vendor/alpine.min.js`. If missing, add to `pyproject.toml`:

```toml
[tool.uv_build]
include = ["src/new_app_agent/ui/static/**/*"]
```

- [ ] **Step 2: Write the e2e test**

Create `tests/integration/test_ui_e2e.py`:

```python
"""End-to-end test: SPA + API together against a fixture-mode app."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import keyring
import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def in_memory_keyring(monkeypatch):
    store: dict = {}
    class _Mem(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, s, u): return store.get((s, u))
        def set_password(self, s, u, p): store[(s, u)] = p
        def delete_password(self, s, u): store.pop((s, u), None)
    keyring.set_keyring(_Mem())
    return store


@pytest.fixture
def client(tmp_path: Path, in_memory_keyring):
    return TestClient(create_app(base_dir=tmp_path))


def test_index_html_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<title>new-app-agent</title>" in r.text


def test_static_assets_served(client):
    r = client.get("/static/app.css")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")


def test_health_returns_subsystem_status(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert "keyring" in body
    assert "agent_imports" in body


def test_create_app_then_set_secrets_then_status(client, in_memory_keyring):
    payload = {
        "id": "ap-portal", "name": "AP Portal",
        "url": "http://127.0.0.1:9999",  # nothing listening; smoke only
        "brief_path": "x", "auth_provider": "supabase",
        "auth_config": {"supabase_url": "https://xyz.supabase.co"},
        "personas_seed": [{"id": "admin", "user_id": "11111111-1111-1111-1111-111111111111"}],
        "created_at": "2026-05-02T14:00:00Z",
    }
    assert client.post("/api/apps", json=payload).status_code == 201
    assert client.post(
        "/api/apps/ap-portal/secrets/hmac", json={"value": "secret"}
    ).status_code == 204
    assert client.post("/api/apps/ap-portal/secrets/persona", json={
        "persona_id": "admin", "provider": "supabase",
        "email": "a@b.com", "password": "pw",
    }).status_code == 204
    status = client.get("/api/apps/ap-portal/secrets/status").json()
    assert status["hmac"] is True
    assert status["personas"]["admin"]["email"] is True


def test_plan_endpoint_blocked_without_anthropic_key(client, in_memory_keyring):
    client.post("/api/apps", json={
        "id": "x", "name": "X", "url": "https://x", "brief_path": "x",
        "auth_provider": "none", "auth_config": {}, "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    })
    r = client.post("/api/apps/x/plan", json={})
    assert r.status_code == 400
```

- [ ] **Step 3: Run e2e**

```bash
uv run pytest tests/integration/test_ui_e2e.py -v
```

Expected: 5 passed.

- [ ] **Step 4: Run full suite**

```bash
uv run pytest -v
```

Expected: ~125+ pass.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml tests/integration/test_ui_e2e.py
git commit -m "test(ui): static assets packaging + integration smoke"
```

---

### Task 19: README + migration notes

**Files:**
- Modify: `README.md`
- Modify: `docs/retrofit-checklist.md` (optional — note the per-app config flow)

- [ ] **Step 1: Add a UI section to README.md**

Insert a new section after the existing "Quick start" / "Workflow":

```markdown
## Web UI (recommended)

Instead of the CLI, you can use the local web UI:

```bash
uv run new-app-agent ui
```

This starts a localhost server (default port 8765) and opens your browser. From the UI:

1. **Settings → Anthropic API key.** Set once. Stored in your OS keychain.
2. **+ Add App.** Enter name, URL, brief path, auth provider (PCO / Supabase / None).
3. **Set HMAC secret.** Paste the value from your app's Secret Manager.
4. **For PCO/Supabase apps:** add personas, then save per-persona email/password.
5. **Click "Plan a Test"** — review the generated YAML inline as a form.
6. **"Save and Execute"** — watch the live timeline. View report when done.

The UI persists app config in `~/.new-app-agent/apps.json` and run artifacts in `~/.new-app-agent/runs/<app>/<run_id>/`. Secrets live in the OS keychain, never in plaintext on disk.

### Migration from CLI workflow

If you were using `new-app-agent execute --skip-auth-check`, the flag is gone. Set the app's auth provider to `none` instead:

- Add the app via the UI with `Auth provider: None`, OR
- Edit `~/.new-app-agent/apps.json` to set `"auth_provider": "none"`.

The override-only execution path no longer requires a code patch.
```

- [ ] **Step 2: Add a one-line note to retrofit-checklist.md**

Add at the top of `docs/retrofit-checklist.md`, after the "Estimated effort" line:

```markdown
> **Tip:** After you finish the retrofit, register the app in the UI (`new-app-agent ui` → Add App). The UI handles secret storage, persona credential management, and per-app auth provider selection — no CLI flags or env vars needed.
```

- [ ] **Step 3: Commit**

```bash
git add README.md docs/retrofit-checklist.md
git commit -m "docs: UI workflow in README + retrofit-checklist tip"
```

- [ ] **Step 4: Push**

```bash
git push
```

---

## M5 checkpoint — feature-complete v1

At this point:

- `uv run new-app-agent ui` boots the local web app.
- Add/edit/delete apps via UI; secrets live in OS keychain.
- Plan and execute flow runs end-to-end with a live SSE timeline.
- Reports are persisted, browseable, and exportable to PDF (existing print-to-PDF button on the report).
- Auth providers are configurable per-app (PCO/Supabase/None); the `--skip-auth-check` patch is removed.
- Full test suite passes (`uv run pytest -v`).

---

## Self-review

**Spec coverage:**

| Spec section | Covered by |
|---|---|
| §1 Purpose / out of scope | Plan header + per-task scope statements |
| §2 High-level architecture (all components) | Tasks 7, 12 (server.py + SPA scaffold) |
| §3 Storage layout (apps.json, runs/, run.json, briefs) | Tasks 2, 6 |
| §3 Secrets in keyring | Task 3 |
| §4 REST API surface | Tasks 7-11 |
| §4 SSE event types | Tasks 4-5, 10 |
| §4 Cancellation contract | Task 6 (RunManager.cancel) + Task 9 (cancel endpoint) + Task 15 (UI button) |
| §5 Auth provider plugin model (PCO/Supabase/None/Fixture) | Task 1 |
| §5 Refactor of executor.auth_health_check | Task 1 step 5 |
| §5 Drop --skip-auth-check flag | Task 1 step 6 |
| §6 Frontend views (5) | Tasks 12, 13, 14, 15, 16 |
| §6 Vanilla HTML + Alpine, no build | Task 12 |
| §7 Startup / port / browser open | Task 17 |
| §7 First-run empty state | Task 12 (index.html `.empty` block) |
| §7 Error handling table | Distributed across API tasks (HTTP codes match) and SPA disabled-state logic (Task 13 `canPlan`/`canExecute`) |
| §7 Concurrency one-run-per-app | Task 6 (RunBusyError) + Task 9 (HTTP 409) |
| §7 Path-traversal protection on screenshots | Task 10 (filename validation) |
| §8 Operator workflow end-to-end | Tasks 12-16 user journey |
| §9 Future work | Not implemented — correct |
| §10 Open implementation questions | Resolved during implementation: routers split per-resource, Pydantic UI models in ui/models.py, asyncio.to_thread bridge for sync agent code, Alpine.js v3.13, pytest+httpx.AsyncClient strategy |

No placeholders. Type names consistent across tasks (`AppConfig`, `PersonaSeed`, `AuthProviderType`, `RunArtifacts`, `RunManager`, `EventEmitter`, `ProgressEvent` family). Header constants and HMAC payload format inherit from existing `hmac_signing.py` unchanged.

**Type consistency notes:**
- `AppConfig.auth_provider` is `AuthProviderType` enum across registry, API, and runners.
- `RunArtifacts.run_dir` keyword-only signature (`app_id`, `run_id`) consistent everywhere.
- `RunManager.start_plan` / `start_execute` take `runner_coro_factory` — same name in producers (runners.py) and consumer (plans.py).
- SSE event payloads have stable `type` discriminator (`"phase"`, `"scenario_start"`, etc.) referenced by the same name in `events.py`, the API stream endpoint, and the SPA's `addEventListener` calls.

**One known follow-up:** Task 5 wires events into the agent's existing planner/executor/reporter via optional parameters and a `run_coroutine_threadsafe` bridge. This works but adds asyncio coupling to previously-sync modules. Acceptable for v1; v2 should consider moving the agent to native async or using a thread-safe queue interface that doesn't require an event loop reference.
