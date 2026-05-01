# Pre-Launch QA Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python CLI agent that performs pre-launch functional QA on Linked UP Church apps, surfacing user-impacting bugs (UI, data, permissions, server errors) before launch.

**Architecture:** Three-phase pipeline (Plan → Execute → Report) built on the Anthropic Python SDK. Phase 1 reads a markdown brief and emits a reviewable YAML test plan. Phase 2 spins up one short-lived Claude-driven sub-agent per scenario, each driving Playwright through a real OAuth health check + identity-override testing path. Phase 3 triages findings via a single Claude call and renders a self-contained HTML report (with PDF export) plus a markdown sidecar.

**Tech Stack:** Python 3.12, uv (project + package manager), Pydantic v2 (data models), Click (CLI), Anthropic Python SDK (Claude calls + tool use), Playwright Python (browser automation), Jinja2 (templates), PyYAML (plan I/O), httpx (HTTP), pytest + pytest-asyncio + pytest-playwright (testing), FastAPI + SQLAlchemy + SQLite (test fixture app).

**Reference spec:** [docs/superpowers/specs/2026-05-01-pre-launch-qa-agent-design.md](../specs/2026-05-01-pre-launch-qa-agent-design.md)

**Milestones:**
- **M1 — Foundation (Tasks 1–7):** project scaffolding, models, HMAC signing, config, test-mode HTTP client, fixture app, browser tools.
- **M2 — Planner & Reporter (Tasks 8–11):** brief → YAML plan; findings → HTML/MD report.
- **M3 — Executor & End-to-End (Tasks 12–17):** auth, sub-agent loop, CLI, full integration test, README.

After each milestone, stop for review before continuing.

---

## Milestone 1 — Foundation

### Task 1: Project scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `.python-version`
- Create: `.gitignore`
- Create: `README.md`
- Create: `src/new_app_agent/__init__.py`
- Create: `tests/__init__.py`
- Create: `tests/unit/__init__.py`
- Create: `tests/integration/__init__.py`

- [ ] **Step 1: Initialize uv project**

Run from repo root:

```bash
uv init --package --name new-app-agent
```

Expected: creates `pyproject.toml`, `src/new_app_agent/`, etc. (uv may also create a sample `.py` file — leave it for now, we'll overwrite later).

- [ ] **Step 2: Pin Python version**

Create `.python-version`:

```
3.12
```

Run:

```bash
uv python pin 3.12
```

Expected: pyproject.toml updated with `requires-python = ">=3.12"`.

- [ ] **Step 3: Add runtime dependencies**

Run:

```bash
uv add anthropic pydantic click playwright jinja2 pyyaml httpx fastapi 'uvicorn[standard]' sqlalchemy
```

Expected: `pyproject.toml` `[project] dependencies` populated; `uv.lock` created.

- [ ] **Step 4: Add dev dependencies**

Run:

```bash
uv add --dev pytest pytest-asyncio pytest-playwright pytest-mock httpx[cli] ruff
```

- [ ] **Step 5: Install Playwright browsers**

Run:

```bash
uv run playwright install chromium
```

Expected: Chromium downloads (~150MB).

- [ ] **Step 6: Write `.gitignore`**

Replace contents of `.gitignore`:

```
__pycache__/
*.pyc
.pytest_cache/
.venv/
.ruff_cache/
*.egg-info/
dist/
build/

# Run artifacts
test-plan.yaml
findings-*.html
findings-*.md
findings-*-screenshots/
storage_state_*.json

# Secrets / config
.env
*.env.local

# OS
.DS_Store
Thumbs.db
```

- [ ] **Step 7: Write top-level `README.md`** (placeholder; fleshed out in Task 17)

```markdown
# new-app-agent

Pre-launch functional QA agent for Linked UP Church apps. See [design spec](docs/superpowers/specs/2026-05-01-pre-launch-qa-agent-design.md) for full architecture.

## Quick start

```
uv sync
uv run new-app-agent --help
```

Full documentation in Task 17 of the implementation plan.
```

- [ ] **Step 8: Create test directories**

```bash
mkdir -p tests/unit tests/integration tests/fixtures
touch tests/__init__.py tests/unit/__init__.py tests/integration/__init__.py
```

- [ ] **Step 9: Add a [project.scripts] entry to pyproject.toml**

Add this section to `pyproject.toml`:

```toml
[project.scripts]
new-app-agent = "new_app_agent.cli:main"
```

The `cli.main` symbol doesn't exist yet — Task 15 wires it up. We're declaring the entry point now so we don't forget.

- [ ] **Step 10: Add a smoke test**

Create `tests/unit/test_smoke.py`:

```python
def test_package_imports():
    import new_app_agent
    assert new_app_agent.__name__ == "new_app_agent"
```

- [ ] **Step 11: Run the smoke test**

```bash
uv run pytest tests/unit/test_smoke.py -v
```

Expected: `1 passed`.

- [ ] **Step 12: Commit**

```bash
git add .gitignore .python-version README.md pyproject.toml uv.lock src/ tests/
git commit -m "chore: project scaffolding"
```

---

### Task 2: Pydantic data models

**Files:**
- Create: `src/new_app_agent/models.py`
- Create: `tests/unit/test_models.py`

- [ ] **Step 1: Write tests for `Persona` and `Scenario`**

Create `tests/unit/test_models.py`:

```python
import pytest
from pydantic import ValidationError

from new_app_agent.models import (
    Persona,
    Scenario,
    TestCategory,
    TestPlan,
    Severity,
    Finding,
    Evidence,
    RunMetadata,
    RunResult,
    AuthHealthResult,
    CleanupResult,
)


def test_persona_minimum():
    p = Persona(id="admin", description="Admin user", custom_fields={})
    assert p.id == "admin"
    assert p.pco_id == ""  # default empty string


def test_persona_with_pco_id():
    p = Persona(
        id="admin",
        description="Admin user",
        pco_id="123",
        custom_fields={"role": "admin"},
    )
    assert p.pco_id == "123"


def test_persona_id_must_be_slug():
    with pytest.raises(ValidationError):
        Persona(id="Admin User!", description="x", custom_fields={})


def test_scenario_requires_test_for():
    with pytest.raises(ValidationError):
        Scenario(
            id="s01_x",
            title="x",
            persona="admin",
            test_for=[],
            expected_outcome="x",
        )


def test_scenario_categories():
    s = Scenario(
        id="s01_submit",
        title="Submit a form",
        persona="applicant",
        test_for=[TestCategory.UI_BREAKAGE, TestCategory.DATA_CORRECTNESS],
        expected_outcome="Form submits and record persists",
    )
    assert TestCategory.UI_BREAKAGE in s.test_for
```

- [ ] **Step 2: Run tests, expect ImportError**

```bash
uv run pytest tests/unit/test_models.py -v
```

Expected: import error (module doesn't exist yet).

- [ ] **Step 3: Implement minimal models**

Create `src/new_app_agent/models.py`:

```python
"""Pydantic models for plans, findings, and run results."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TestCategory(str, Enum):
    UI_BREAKAGE = "ui_breakage"
    DATA_CORRECTNESS = "data_correctness"
    PERMISSIONS = "permissions"
    SERVER_ERRORS = "server_errors"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ScenarioStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"


class Persona(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str
    pco_id: str = ""
    custom_fields: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError("persona id must be a slug (alphanumeric, _, -)")
        return v


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    persona: str  # references Persona.id
    test_for: list[TestCategory] = Field(min_length=1)
    expected_outcome: str


class Concern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


class TestPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    app: str
    brief_path: str
    target_url: str
    generated_at: datetime
    personas: list[Persona]
    scenarios: list[Scenario]
    concerns: list[Concern] = Field(default_factory=list)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screenshot_b64: Optional[str] = None
    console_errors: list[str] = Field(default_factory=list)
    network_errors: list[str] = Field(default_factory=list)
    repro_steps: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Severity
    category: TestCategory
    title: str
    description: str
    persona_id: str
    scenario_id: str
    evidence: Evidence = Field(default_factory=Evidence)


class AuthHealthResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona_id: str
    success: bool
    error: Optional[str] = None


class CleanupResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    success: bool
    deleted_counts: dict[str, int] = Field(default_factory=dict)
    error: Optional[str] = None


class RunMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    app: str
    brief_path: str
    target_url: str
    started_at: datetime
    finished_at: datetime
    duration_seconds: float


class ScenarioResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    status: ScenarioStatus
    summary: str
    log: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class RunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metadata: RunMetadata
    auth_health: list[AuthHealthResult]
    scenario_results: list[ScenarioResult]
    cleanup: CleanupResult
    plan: TestPlan
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/unit/test_models.py -v
```

Expected: all pass.

- [ ] **Step 5: Add tests for `Finding` and `RunResult`**

Append to `tests/unit/test_models.py`:

```python
def test_finding_minimum():
    f = Finding(
        severity=Severity.CRITICAL,
        category=TestCategory.PERMISSIONS,
        title="Reviewer can edit applicant data",
        description="Reviewer's edit form was visible on applicant detail page",
        persona_id="reviewer",
        scenario_id="s07_reviewer_edit",
    )
    assert f.severity == Severity.CRITICAL
    assert f.evidence.console_errors == []


def test_finding_with_evidence():
    f = Finding(
        severity=Severity.HIGH,
        category=TestCategory.UI_BREAKAGE,
        title="x",
        description="x",
        persona_id="p",
        scenario_id="s",
        evidence=Evidence(
            screenshot_b64="abc",
            console_errors=["TypeError: undefined"],
            repro_steps=["Open /admin", "Click Submit"],
        ),
    )
    assert f.evidence.screenshot_b64 == "abc"
    assert len(f.evidence.repro_steps) == 2


def test_test_plan_round_trips():
    plan = TestPlan(
        version=1,
        app="Test App",
        brief_path="./brief.md",
        target_url="https://test.local",
        generated_at=datetime(2026, 5, 1, 14, 0, 0),
        personas=[Persona(id="admin", description="Admin", custom_fields={})],
        scenarios=[
            Scenario(
                id="s01",
                title="x",
                persona="admin",
                test_for=[TestCategory.UI_BREAKAGE],
                expected_outcome="x",
            )
        ],
    )
    json_str = plan.model_dump_json()
    plan2 = TestPlan.model_validate_json(json_str)
    assert plan2 == plan
```

- [ ] **Step 6: Run tests**

```bash
uv run pytest tests/unit/test_models.py -v
```

Expected: all 7 pass.

- [ ] **Step 7: Commit**

```bash
git add src/new_app_agent/models.py tests/unit/test_models.py
git commit -m "feat: add core Pydantic models for plans, findings, run results"
```

---

### Task 3: HMAC signing utility

**Files:**
- Create: `src/new_app_agent/hmac_signing.py`
- Create: `tests/unit/test_hmac_signing.py`

The agent and apps share an HMAC secret. The agent builds signed headers; apps verify them. We implement both sides here so unit tests can validate round-trip behavior, and the verifier code can be ported into the fixture app later.

- [ ] **Step 1: Write tests for sign/verify round-trip**

Create `tests/unit/test_hmac_signing.py`:

```python
import time

import pytest

from new_app_agent.hmac_signing import (
    DEFAULT_MAX_AGE_SECONDS,
    build_test_mode_headers,
    sign,
    verify,
)


def test_sign_is_deterministic():
    sig1 = sign(secret="s3cret", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    sig2 = sign(secret="s3cret", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    assert sig1 == sig2
    assert len(sig1) == 64  # SHA-256 hex


def test_sign_changes_with_secret():
    a = sign(secret="a", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    b = sign(secret="b", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    assert a != b


def test_verify_round_trip():
    secret = "shared-secret"
    ts = str(int(time.time()))
    sig = sign(secret=secret, test_mode="1", user_id="42", run_id="r1", timestamp=ts)
    assert verify(
        secret=secret,
        test_mode="1",
        user_id="42",
        run_id="r1",
        timestamp=ts,
        signature=sig,
    )


def test_verify_rejects_tampered_user():
    secret = "shared-secret"
    ts = str(int(time.time()))
    sig = sign(secret=secret, test_mode="1", user_id="42", run_id="r1", timestamp=ts)
    assert not verify(
        secret=secret,
        test_mode="1",
        user_id="999",  # tampered
        run_id="r1",
        timestamp=ts,
        signature=sig,
    )


def test_verify_rejects_old_timestamp():
    secret = "shared-secret"
    old_ts = str(int(time.time()) - DEFAULT_MAX_AGE_SECONDS - 10)
    sig = sign(secret=secret, test_mode="1", user_id="42", run_id="r1", timestamp=old_ts)
    assert not verify(
        secret=secret,
        test_mode="1",
        user_id="42",
        run_id="r1",
        timestamp=old_ts,
        signature=sig,
    )


def test_build_headers_returns_full_set():
    headers = build_test_mode_headers(secret="s", user_id="123", run_id="r1")
    assert headers["X-Test-Mode"] == "1"
    assert headers["X-Test-User-Id"] == "123"
    assert headers["X-Test-Run-Id"] == "r1"
    assert headers["X-Test-Mode-Timestamp"].isdigit()
    assert len(headers["X-Test-Mode-Signature"]) == 64
```

- [ ] **Step 2: Run tests, expect ImportError**

```bash
uv run pytest tests/unit/test_hmac_signing.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement `hmac_signing.py`**

Create `src/new_app_agent/hmac_signing.py`:

```python
"""HMAC signing for the test-mode header contract.

Both sides of the contract live here so unit tests can round-trip and the
verifier can be ported into target apps.
"""

from __future__ import annotations

import hashlib
import hmac
import time

DEFAULT_MAX_AGE_SECONDS = 60

# Header names — keep in lockstep with the design spec.
H_TEST_MODE = "X-Test-Mode"
H_USER_ID = "X-Test-User-Id"
H_RUN_ID = "X-Test-Run-Id"
H_TIMESTAMP = "X-Test-Mode-Timestamp"
H_SIGNATURE = "X-Test-Mode-Signature"


def _payload(test_mode: str, user_id: str, run_id: str, timestamp: str) -> bytes:
    return f"{test_mode}|{user_id}|{run_id}|{timestamp}".encode("utf-8")


def sign(*, secret: str, test_mode: str, user_id: str, run_id: str, timestamp: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        _payload(test_mode, user_id, run_id, timestamp),
        hashlib.sha256,
    ).hexdigest()


def verify(
    *,
    secret: str,
    test_mode: str,
    user_id: str,
    run_id: str,
    timestamp: str,
    signature: str,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
) -> bool:
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > max_age_seconds:
        return False
    expected = sign(
        secret=secret,
        test_mode=test_mode,
        user_id=user_id,
        run_id=run_id,
        timestamp=timestamp,
    )
    return hmac.compare_digest(expected, signature)


def build_test_mode_headers(*, secret: str, user_id: str, run_id: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    sig = sign(
        secret=secret,
        test_mode="1",
        user_id=user_id,
        run_id=run_id,
        timestamp=timestamp,
    )
    return {
        H_TEST_MODE: "1",
        H_USER_ID: user_id,
        H_RUN_ID: run_id,
        H_TIMESTAMP: timestamp,
        H_SIGNATURE: sig,
    }
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/unit/test_hmac_signing.py -v
```

Expected: all 6 pass.

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/hmac_signing.py tests/unit/test_hmac_signing.py
git commit -m "feat: HMAC signing for test-mode headers"
```

---

### Task 4: Configuration (env-based settings)

**Files:**
- Create: `src/new_app_agent/config.py`
- Create: `tests/unit/test_config.py`

- [ ] **Step 1: Write tests**

Create `tests/unit/test_config.py`:

```python
import pytest

from new_app_agent.config import Config, ConfigError


def test_config_loads_required(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("TEST_MODE_HMAC_SECRET", "shh")
    cfg = Config.from_env()
    assert cfg.anthropic_api_key == "sk-ant-x"
    assert cfg.test_mode_hmac_secret == "shh"
    assert cfg.claude_model.startswith("claude-")  # default model picked


def test_config_missing_required(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TEST_MODE_HMAC_SECRET", raising=False)
    with pytest.raises(ConfigError):
        Config.from_env()
```

- [ ] **Step 2: Run tests, expect ImportError**

- [ ] **Step 3: Implement config.py**

Create `src/new_app_agent/config.py`:

```python
"""Process-wide configuration loaded from environment."""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_PLANNER_MODEL = "claude-opus-4-7"
DEFAULT_EXECUTOR_MODEL = "claude-sonnet-4-6"
DEFAULT_REPORTER_MODEL = "claude-opus-4-7"


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Config:
    anthropic_api_key: str
    test_mode_hmac_secret: str
    claude_model: str = DEFAULT_PLANNER_MODEL
    executor_model: str = DEFAULT_EXECUTOR_MODEL
    reporter_model: str = DEFAULT_REPORTER_MODEL

    @classmethod
    def from_env(cls) -> "Config":
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        secret = os.environ.get("TEST_MODE_HMAC_SECRET")
        missing = [name for name, val in
                   (("ANTHROPIC_API_KEY", api_key), ("TEST_MODE_HMAC_SECRET", secret))
                   if not val]
        if missing:
            raise ConfigError(
                f"Missing required environment variables: {', '.join(missing)}"
            )
        return cls(
            anthropic_api_key=api_key,
            test_mode_hmac_secret=secret,
            claude_model=os.environ.get("CLAUDE_MODEL", DEFAULT_PLANNER_MODEL),
            executor_model=os.environ.get("EXECUTOR_MODEL", DEFAULT_EXECUTOR_MODEL),
            reporter_model=os.environ.get("REPORTER_MODEL", DEFAULT_REPORTER_MODEL),
        )
```

- [ ] **Step 4: Run tests, expect pass**

```bash
uv run pytest tests/unit/test_config.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/config.py tests/unit/test_config.py
git commit -m "feat: env-based configuration"
```

---

### Task 5: Test-mode HTTP client

**Files:**
- Create: `src/new_app_agent/test_mode_client.py`
- Create: `tests/unit/test_test_mode_client.py`

A thin httpx wrapper that automatically attaches HMAC-signed test-mode headers.

- [ ] **Step 1: Write tests using `httpx.MockTransport`**

Create `tests/unit/test_test_mode_client.py`:

```python
import json
from uuid import UUID

import httpx
import pytest

from new_app_agent.hmac_signing import (
    H_RUN_ID,
    H_SIGNATURE,
    H_TEST_MODE,
    H_TIMESTAMP,
    H_USER_ID,
)
from new_app_agent.test_mode_client import TestModeClient


def _capturing_transport(captured: list):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path.endswith("/cleanup"):
            return httpx.Response(200, json={"deleted": {"records": 3}})
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"live_test_records": 0})
        return httpx.Response(200, json={"ok": True})
    return httpx.MockTransport(handler)


def test_client_attaches_test_mode_headers():
    captured: list[httpx.Request] = []
    client = TestModeClient(
        base_url="http://app.local",
        secret="shh",
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        transport=_capturing_transport(captured),
    )
    client.get("/some/path", user_id="123")
    assert len(captured) == 1
    h = captured[0].headers
    assert h[H_TEST_MODE] == "1"
    assert h[H_USER_ID] == "123"
    assert h[H_RUN_ID] == "00000000-0000-0000-0000-000000000001"
    assert h[H_TIMESTAMP].isdigit()
    assert len(h[H_SIGNATURE]) == 64


def test_client_cleanup_returns_summary():
    captured: list[httpx.Request] = []
    client = TestModeClient(
        base_url="http://app.local",
        secret="shh",
        run_id=UUID("00000000-0000-0000-0000-000000000002"),
        transport=_capturing_transport(captured),
    )
    summary = client.cleanup()
    assert summary == {"records": 3}
    assert captured[0].method == "POST"
    assert captured[0].url.path == "/admin/test/cleanup"


def test_client_status_returns_count():
    captured: list[httpx.Request] = []
    client = TestModeClient(
        base_url="http://app.local",
        secret="shh",
        run_id=UUID("00000000-0000-0000-0000-000000000003"),
        transport=_capturing_transport(captured),
    )
    count = client.status_live_test_records()
    assert count == 0
    assert captured[0].url.path == "/admin/test/status"
```

- [ ] **Step 2: Run tests, expect ImportError**

- [ ] **Step 3: Implement client**

Create `src/new_app_agent/test_mode_client.py`:

```python
"""HTTP client that automatically attaches test-mode headers."""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

import httpx

from .hmac_signing import build_test_mode_headers


class TestModeClient:
    """Wraps httpx.Client; injects test-mode headers per request."""

    def __init__(
        self,
        *,
        base_url: str,
        secret: str,
        run_id: UUID,
        transport: Optional[httpx.BaseTransport] = None,
        timeout: float = 15.0,
    ) -> None:
        self._secret = secret
        self._run_id = str(run_id)
        self._client = httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
        )

    def _headers(self, *, user_id: str, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
        h = build_test_mode_headers(
            secret=self._secret, user_id=user_id, run_id=self._run_id
        )
        if extra:
            h.update(extra)
        return h

    def get(self, path: str, *, user_id: str = "", **kw: Any) -> httpx.Response:
        kw.setdefault("headers", {}).update(self._headers(user_id=user_id))
        return self._client.get(path, **kw)

    def post(self, path: str, *, user_id: str = "", **kw: Any) -> httpx.Response:
        kw.setdefault("headers", {}).update(self._headers(user_id=user_id))
        return self._client.post(path, **kw)

    def cleanup(self) -> dict[str, int]:
        resp = self.post("/admin/test/cleanup")
        resp.raise_for_status()
        return resp.json().get("deleted", {})

    def status_live_test_records(self) -> int:
        resp = self.get("/admin/test/status")
        resp.raise_for_status()
        return int(resp.json()["live_test_records"])

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "TestModeClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
```

- [ ] **Step 4: Run tests**

```bash
uv run pytest tests/unit/test_test_mode_client.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/test_mode_client.py tests/unit/test_test_mode_client.py
git commit -m "feat: test-mode HTTP client with auto-attached HMAC headers"
```

---

### Task 6: Test-fixture FastAPI app

**Files:**
- Create: `tests/fixtures/fixture_app/__init__.py`
- Create: `tests/fixtures/fixture_app/main.py`
- Create: `tests/fixtures/fixture_app/db.py`
- Create: `tests/fixtures/fixture_app/auth.py`
- Create: `tests/fixtures/briefs/fixture-app-brief.md`
- Create: `tests/integration/test_fixture_app.py`

The fixture app implements the full Tier-1 test-mode contract (HMAC verification, identity override, record tagging, notification suppression, cleanup, status). It serves three purposes: (1) it's the integration target for the agent's end-to-end tests; (2) it's a reference implementation operators can mirror when retrofitting real apps; (3) it's small enough to debug the contract end-to-end.

The fixture app exposes:
- `GET /` — public landing page
- `GET /login?as=<persona_id>` — fixture-only "OAuth" replacement that sets a session cookie. Real apps use real PCO OAuth.
- `GET /me` — returns the current user (from session OR test-mode override).
- `POST /requests` — applicant submits a "request" (creates a row, "sends" a notification suppressed in test mode).
- `GET /requests/{id}` — show a request.
- `GET /admin/queue` — admin-only list of requests.
- `POST /admin/test/cleanup` — required.
- `GET /admin/test/status` — required.

- [ ] **Step 1: Implement DB module**

Create `tests/fixtures/fixture_app/db.py`:

```python
"""SQLite + SQLAlchemy schema for the fixture app."""

from __future__ import annotations

from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship


class Base(DeclarativeBase):
    pass


class Request(Base):
    __tablename__ = "requests"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    body = Column(String, nullable=False)
    status = Column(String, nullable=False, default="pending")
    is_test = Column(Boolean, nullable=False, default=False)
    test_run_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    request_id = Column(Integer, ForeignKey("requests.id"), nullable=False)
    actor_user_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    is_test = Column(Boolean, nullable=False, default=False)
    test_run_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


def make_engine(url: str = "sqlite:///./fixture_app.db"):
    eng = create_engine(url, future=True)
    Base.metadata.create_all(eng)
    return eng
```

- [ ] **Step 2: Implement auth/middleware module**

Create `tests/fixtures/fixture_app/auth.py`:

```python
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
```

- [ ] **Step 3: Implement main app module**

Create `tests/fixtures/fixture_app/main.py`:

```python
"""Fixture FastAPI app exercising the full test-mode contract."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .auth import TestModeContext, resolve_user
from .db import AuditLog, Request as RequestRow, make_engine

log = logging.getLogger("fixture_app")
engine = make_engine()


def _session() -> Session:
    return Session(engine, expire_on_commit=False)


def get_request_state(request: Request) -> tuple[Optional[dict], Optional[TestModeContext]]:
    return resolve_user(request)


def require_user(state=Depends(get_request_state)):
    user, ctx = state
    if not user:
        raise HTTPException(401, "not authenticated")
    return user, ctx


def require_admin(state=Depends(get_request_state)):
    user, ctx = state
    if not user:
        raise HTTPException(401, "not authenticated")
    if user["role"] != "admin":
        raise HTTPException(403, "admin only")
    return user, ctx


def send_email(to: str, subject: str, body: str, *, test_mode: bool) -> None:
    if test_mode:
        log.info("[suppressed-email] to=%s subject=%s", to, subject)
        return
    # Real apps would dispatch via SMTP here.
    log.info("EMAIL to=%s subject=%s body=%s", to, subject, body)


app = FastAPI()


@app.get("/")
def root():
    return {"message": "fixture app"}


@app.get("/login")
def login(as_: str, response: Response):
    # Fixture-only login. Real apps use real OAuth.
    if as_ not in {"u_applicant", "u_reviewer", "u_admin"}:
        raise HTTPException(400, "unknown persona")
    response.set_cookie("fixture_session", as_, httponly=True)
    return {"logged_in_as": as_}


@app.get("/me")
def me(state=Depends(require_user)):
    user, _ = state
    return user


class RequestIn(BaseModel):
    title: str
    body: str


@app.post("/requests")
def create_request(payload: RequestIn, state=Depends(require_user)):
    user, ctx = state
    is_test = ctx is not None
    with _session() as s:
        row = RequestRow(
            user_id=user["id"],
            title=payload.title,
            body=payload.body,
            is_test=is_test,
            test_run_id=ctx.run_id if ctx else None,
        )
        s.add(row)
        s.flush()
        audit = AuditLog(
            request_id=row.id,
            actor_user_id=user["id"],
            action="created",
            is_test=is_test,
            test_run_id=ctx.run_id if ctx else None,
        )
        s.add(audit)
        s.commit()
        rid = row.id
    send_email(
        to="reviewer@example.com",
        subject="New request",
        body=payload.title,
        test_mode=is_test,
    )
    return {"id": rid, "status": "pending"}


@app.get("/requests/{rid}")
def get_request(rid: int, state=Depends(require_user)):
    user, _ = state
    with _session() as s:
        row = s.get(RequestRow, rid)
        if not row:
            raise HTTPException(404)
        if user["role"] == "applicant" and row.user_id != user["id"]:
            raise HTTPException(403)
        return {
            "id": row.id, "title": row.title, "body": row.body,
            "status": row.status, "user_id": row.user_id,
        }


@app.get("/admin/queue")
def admin_queue(state=Depends(require_admin)):
    with _session() as s:
        rows = s.query(RequestRow).filter(RequestRow.status == "pending").all()
        return [{"id": r.id, "title": r.title, "user_id": r.user_id} for r in rows]


@app.post("/admin/test/cleanup")
def cleanup(request: Request):
    _, ctx = resolve_user(request)
    if not ctx:
        raise HTTPException(401, "test-mode required")
    with _session() as s:
        audits = s.query(AuditLog).filter(AuditLog.test_run_id == ctx.run_id).delete()
        reqs = s.query(RequestRow).filter(RequestRow.test_run_id == ctx.run_id).delete()
        s.commit()
    return {"deleted": {"audit_logs": audits, "requests": reqs}}


@app.get("/admin/test/status")
def status(request: Request):
    _, ctx = resolve_user(request)
    if not ctx:
        raise HTTPException(401, "test-mode required")
    with _session() as s:
        live = (
            s.query(RequestRow).filter(RequestRow.is_test == True).count()  # noqa: E712
            + s.query(AuditLog).filter(AuditLog.is_test == True).count()  # noqa: E712
        )
    return {"live_test_records": live}
```

- [ ] **Step 4: Write the fixture app brief (used as input in M2 tests)**

Create `tests/fixtures/briefs/fixture-app-brief.md`:

```markdown
# Fixture App — Technical Brief

## Overview

A minimal "request approval" app used to integration-test the QA agent.

## Personas (PCO custom field: `app_role`)

- **Applicant** (`app_role: applicant`) — submits requests, sees only their own.
- **Reviewer** (`app_role: reviewer`) — sees pending requests in `/admin/queue`.
- **Admin** (`app_role: admin`) — same as reviewer plus future approval powers.

## Permissions

- `/admin/queue` is admin-only. Applicants and reviewers must receive 403.
- Applicants can only see their own request detail (`GET /requests/{id}`).

## User flows

1. Applicant logs in, posts a new request via `POST /requests` with title + body. Request appears with `status=pending`.
2. Admin views `/admin/queue` and sees the new pending request.
3. Submitting a request triggers an email notification (suppressed in test mode).

## Out of scope

- Approval workflow itself (intentionally not implemented in fixture).
- Edit / delete of submitted requests.
```

- [ ] **Step 5: Write a startup integration test for the fixture app**

Create `tests/integration/test_fixture_app.py`:

```python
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
    # Sanity: a request without test-mode headers is unauthenticated.
    client = TestClient(app)
    assert client.get("/me").status_code == 401
```

- [ ] **Step 6: Run integration tests**

```bash
uv run pytest tests/integration/test_fixture_app.py -v
```

Expected: all 6 pass.

- [ ] **Step 7: Commit**

```bash
git add tests/fixtures/ tests/integration/test_fixture_app.py
git commit -m "feat(test-fixtures): FastAPI fixture app with full test-mode contract"
```

---

### Task 7: Browser tools (Playwright wrapper)

**Files:**
- Create: `src/new_app_agent/browser_tools.py`
- Create: `tests/integration/test_browser_tools.py`

The browser tools layer exposes a deterministic interface to Playwright. `BrowserSession.observe()` returns a structured snapshot (numbered interactive elements, recent console errors, recent 4xx/5xx network responses). All other methods take element IDs from that snapshot. This is the foundation for the executor's tool layer in Task 13.

- [ ] **Step 1: Write integration test against a static HTML page**

Create `tests/integration/test_browser_tools.py`:

```python
from pathlib import Path

import pytest

from new_app_agent.browser_tools import BrowserSession


HTML = """
<!DOCTYPE html>
<html><body>
  <h1>Fixture page</h1>
  <a id="link" href="#go">Go</a>
  <input id="name" name="name" type="text" />
  <button id="submit">Submit</button>
  <script>
    document.getElementById("submit").addEventListener("click", () => {
      console.error("intentional error for test");
      document.body.appendChild(document.createTextNode(" SUBMITTED"));
    });
  </script>
</body></html>
"""


@pytest.fixture
def html_file(tmp_path):
    p = tmp_path / "page.html"
    p.write_text(HTML, encoding="utf-8")
    return p


def test_navigate_and_observe_returns_elements(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        kinds = {e["role"] for e in snap["interactive_elements"]}
        assert "button" in kinds
        assert "link" in kinds
        assert "textbox" in kinds


def test_click_by_id_then_text_appears(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        submit_id = next(
            e["id"] for e in snap["interactive_elements"]
            if e["role"] == "button" and e["text"] == "Submit"
        )
        session.click(submit_id)
        snap2 = session.observe()
        assert "SUBMITTED" in snap2["page_text"]


def test_observe_captures_console_errors(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        submit_id = next(
            e["id"] for e in snap["interactive_elements"]
            if e["role"] == "button"
        )
        session.click(submit_id)
        snap2 = session.observe()
        assert any("intentional error" in err for err in snap2["console_errors"])


def test_fill_and_observe_value(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        name_id = next(
            e["id"] for e in snap["interactive_elements"]
            if e["role"] == "textbox"
        )
        session.fill(name_id, "Alice")
        snap2 = session.observe()
        textbox = next(
            e for e in snap2["interactive_elements"] if e["id"] == name_id
        )
        assert textbox["value"] == "Alice"


def test_screenshot_returns_bytes(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        png = session.screenshot()
        assert png.startswith(b"\x89PNG")
```

- [ ] **Step 2: Run tests, expect ImportError**

- [ ] **Step 3: Implement BrowserSession**

Create `src/new_app_agent/browser_tools.py`:

```python
"""Playwright-backed BrowserSession used by executor sub-agents."""

from __future__ import annotations

from contextlib import suppress
from typing import Any, Optional

from playwright.sync_api import (
    BrowserContext,
    ConsoleMessage,
    Page,
    Playwright,
    Response,
    sync_playwright,
)


class BrowserSession:
    """One Playwright context with a single page; structured observation."""

    def __init__(
        self,
        *,
        headless: bool = True,
        extra_headers: Optional[dict[str, str]] = None,
        storage_state: Optional[str] = None,
    ) -> None:
        self._headless = headless
        self._extra_headers = dict(extra_headers or {})
        self._storage_state = storage_state
        self._pw: Optional[Playwright] = None
        self._ctx: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._console_errors: list[str] = []
        self._network_errors: list[str] = []

    def __enter__(self) -> "BrowserSession":
        self._pw = sync_playwright().start()
        browser = self._pw.chromium.launch(headless=self._headless)
        self._ctx = browser.new_context(
            extra_http_headers=self._extra_headers,
            storage_state=self._storage_state,
        )
        self._page = self._ctx.new_page()
        self._page.on("console", self._on_console)
        self._page.on("response", self._on_response)
        return self

    def __exit__(self, *_: Any) -> None:
        with suppress(Exception):
            if self._ctx is not None:
                self._ctx.close()
        with suppress(Exception):
            if self._pw is not None:
                self._pw.stop()

    def _on_console(self, msg: ConsoleMessage) -> None:
        if msg.type == "error":
            self._console_errors.append(msg.text)

    def _on_response(self, resp: Response) -> None:
        if resp.status >= 400:
            self._network_errors.append(f"{resp.status} {resp.request.method} {resp.url}")

    @property
    def page(self) -> Page:
        assert self._page is not None, "BrowserSession not entered"
        return self._page

    def navigate(self, url: str, *, timeout_ms: int = 15000) -> None:
        self.page.goto(url, timeout=timeout_ms)

    def click(self, element_id: int) -> None:
        loc = self._locator_for(element_id)
        loc.click()

    def fill(self, element_id: int, value: str) -> None:
        loc = self._locator_for(element_id)
        loc.fill(value)

    def screenshot(self) -> bytes:
        return self.page.screenshot()

    def wait_for(self, text: str, *, timeout_ms: int = 5000) -> None:
        self.page.get_by_text(text, exact=False).first.wait_for(timeout=timeout_ms)

    def observe(self) -> dict[str, Any]:
        """Snapshot current page state.

        Returns dict with: url, title, page_text (truncated),
        interactive_elements (id-numbered list), console_errors, network_errors.
        """
        elements = self._collect_interactive_elements()
        snap = {
            "url": self.page.url,
            "title": self.page.title(),
            "page_text": self.page.locator("body").inner_text()[:5000],
            "interactive_elements": elements,
            "console_errors": list(self._console_errors[-20:]),
            "network_errors": list(self._network_errors[-20:]),
        }
        return snap

    def _locator_for(self, element_id: int):
        # Re-collect to ensure id is still valid, then click via accessibility chain.
        elements = self._collect_interactive_elements()
        for e in elements:
            if e["id"] == element_id:
                return self.page.locator(e["selector"])
        raise ValueError(f"element_id {element_id} not found in current snapshot")

    def _collect_interactive_elements(self) -> list[dict[str, Any]]:
        # Fast, deterministic enumeration via JS.
        items = self.page.evaluate(
            r"""
            () => {
              const out = [];
              const els = document.querySelectorAll(
                "a, button, input, select, textarea, [role=button], [role=link]"
              );
              els.forEach((el, idx) => {
                const tag = el.tagName.toLowerCase();
                const role = (() => {
                  if (tag === "a") return "link";
                  if (tag === "button" || el.getAttribute("role") === "button") return "button";
                  if (tag === "select") return "select";
                  if (tag === "textarea") return "textbox";
                  if (tag === "input") {
                    const t = (el.getAttribute("type") || "text").toLowerCase();
                    if (t === "checkbox") return "checkbox";
                    if (t === "radio") return "radio";
                    if (t === "submit" || t === "button") return "button";
                    return "textbox";
                  }
                  return tag;
                })();
                let selector = "";
                if (el.id) selector = "#" + CSS.escape(el.id);
                else if (el.getAttribute("name"))
                  selector = `${tag}[name="${el.getAttribute("name")}"]`;
                else selector = tag + ":nth-of-type(" + (idx + 1) + ")";
                out.push({
                  id: idx + 1,
                  role,
                  text: (el.innerText || el.value || el.placeholder || "").trim().slice(0, 120),
                  value: el.value || "",
                  href: el.href || null,
                  selector,
                });
              });
              return out;
            }
            """
        )
        return items
```

- [ ] **Step 4: Run integration tests**

```bash
uv run pytest tests/integration/test_browser_tools.py -v
```

Expected: 5 passed. (May be slow on first run due to browser launch.)

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/browser_tools.py tests/integration/test_browser_tools.py
git commit -m "feat: Playwright-backed BrowserSession with structured observation"
```

---

### M1 checkpoint

Stop here for review. At this point the foundation works: HMAC headers round-trip, the test-mode HTTP client signs requests, the fixture app implements the full Tier-1 contract end-to-end, and the browser tools observe pages deterministically. Run the full unit + integration suite to confirm green:

```bash
uv run pytest -v
```

Expected: ~20 tests pass.

---

## Milestone 2 — Planner & Reporter

### Task 8: Planner Pydantic schema for tool-use output

**Files:**
- Modify: `src/new_app_agent/models.py`
- Modify: `tests/unit/test_models.py`

Anthropic's tool-use API takes a JSON schema; we'll use Pydantic to define the exact shape the planner is allowed to produce, then convert to a JSON schema at call time.

- [ ] **Step 1: Append `PlannerOutput` to `models.py`**

Add at the bottom of `src/new_app_agent/models.py`:

```python
class PlannerPersona(BaseModel):
    """Persona shape produced by the planner (no pco_id yet)."""
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str
    custom_fields: dict[str, str] = Field(default_factory=dict)


class PlannerScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    persona: str
    test_for: list[TestCategory] = Field(min_length=1)
    expected_outcome: str


class PlannerOutput(BaseModel):
    """Raw structured output from the planner Claude call."""
    model_config = ConfigDict(extra="forbid")

    app: str
    personas: list[PlannerPersona]
    scenarios: list[PlannerScenario]
    concerns: list[str] = Field(default_factory=list)
```

- [ ] **Step 2: Add a unit test that the schema serializes to JSON Schema**

Append to `tests/unit/test_models.py`:

```python
from new_app_agent.models import PlannerOutput


def test_planner_output_json_schema_has_required_fields():
    schema = PlannerOutput.model_json_schema()
    assert schema["type"] == "object"
    assert "app" in schema["required"]
    assert "personas" in schema["required"]
    assert "scenarios" in schema["required"]
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/unit/test_models.py -v
```

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/models.py tests/unit/test_models.py
git commit -m "feat: Pydantic schema for planner tool-use output"
```

---

### Task 9: Planner — Claude call + YAML I/O

**Files:**
- Create: `src/new_app_agent/planner.py`
- Create: `src/new_app_agent/yaml_io.py`
- Create: `tests/unit/test_planner.py`
- Create: `tests/unit/test_yaml_io.py`
- Create: `src/new_app_agent/prompts/planner_system.md`

The planner reads a brief, calls Claude with a tool-use schema, validates the response, merges in the operator-supplied bits (`pco_id` defaults to ""), and returns a full `TestPlan`. A separate `yaml_io` module handles round-tripping plans through YAML.

- [ ] **Step 1: Write the planner system prompt**

Create `src/new_app_agent/prompts/planner_system.md`:

```markdown
You are a meticulous QA test planner for an internal church staff app.

Your job: read a technical brief and produce a structured test plan that
exercises (1) UI breakage, (2) data correctness, (3) permission boundaries,
and (4) server-error conditions. The plan will be reviewed by a human
before any test runs.

## Hard requirements

1. The brief MUST contain explicit access control / permission rules. If it
   does not, your output MUST contain a single concern: "BRIEF_LACKS_PERMISSIONS"
   and an empty personas/scenarios list.
2. Every persona corresponds to a distinct PCO custom-field configuration.
   Use the field names exactly as they appear in the brief.
3. Every scenario MUST be tagged with at least one TestCategory.
4. Generate negative scenarios for every permission boundary the brief
   declares (e.g., "applicant cannot access /admin").
5. Scenario IDs use lowercase snake_case starting with `s` and a 2-digit
   number, e.g. `s01_submit_request`.

## Style

- Scenario titles are short, action-oriented, and reference the persona.
- Expected outcomes describe observable behavior, not implementation details.
- Concerns are short imperative sentences listing things you could not infer.
- If the operator passed a focus filter, only include scenarios matching it.
```

- [ ] **Step 2: Write tests for `yaml_io`**

Create `tests/unit/test_yaml_io.py`:

```python
from datetime import datetime
from pathlib import Path

from new_app_agent.models import (
    Concern,
    Persona,
    Scenario,
    TestCategory,
    TestPlan,
)
from new_app_agent.yaml_io import dump_plan, load_plan


def _sample_plan() -> TestPlan:
    return TestPlan(
        version=1,
        app="Sample",
        brief_path="./brief.md",
        target_url="https://app.local",
        generated_at=datetime(2026, 5, 1, 14, 0, 0),
        personas=[
            Persona(id="admin", description="Admin", pco_id="", custom_fields={"role": "admin"}),
        ],
        scenarios=[
            Scenario(
                id="s01_x", title="x", persona="admin",
                test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x",
            )
        ],
        concerns=[Concern(text="example concern")],
    )


def test_round_trip(tmp_path: Path):
    plan = _sample_plan()
    p = tmp_path / "plan.yaml"
    dump_plan(plan, p)
    loaded = load_plan(p)
    assert loaded == plan


def test_dump_uses_block_style(tmp_path: Path):
    plan = _sample_plan()
    p = tmp_path / "plan.yaml"
    dump_plan(plan, p)
    text = p.read_text()
    assert "personas:" in text
    assert "{" not in text  # not flow style
```

- [ ] **Step 3: Implement `yaml_io.py`**

Create `src/new_app_agent/yaml_io.py`:

```python
"""YAML serialization for TestPlan."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from .models import TestPlan


def dump_plan(plan: TestPlan, path: Path) -> None:
    # Round-trip via JSON to coerce datetimes/enums into primitives.
    data = json.loads(plan.model_dump_json())
    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True)
    path.write_text(text, encoding="utf-8")


def load_plan(path: Path) -> TestPlan:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return TestPlan.model_validate(data)
```

- [ ] **Step 4: Run yaml_io tests**

```bash
uv run pytest tests/unit/test_yaml_io.py -v
```

- [ ] **Step 5: Write tests for the planner with a mocked Claude client**

Create `tests/unit/test_planner.py`:

```python
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from new_app_agent.models import PlannerOutput, TestCategory, TestPlan
from new_app_agent.planner import PlannerError, plan_from_brief


def _stub_planner_output() -> dict:
    return {
        "app": "Sample App",
        "personas": [
            {"id": "applicant", "description": "Submitter", "custom_fields": {"role": "applicant"}},
            {"id": "admin", "description": "Admin", "custom_fields": {"role": "admin"}},
        ],
        "scenarios": [
            {
                "id": "s01_submit",
                "title": "Applicant submits a request",
                "persona": "applicant",
                "test_for": ["data_correctness", "server_errors"],
                "expected_outcome": "Request appears in admin queue",
            },
            {
                "id": "s10_block_admin",
                "title": "Applicant blocked from admin",
                "persona": "applicant",
                "test_for": ["permissions"],
                "expected_outcome": "403",
            },
        ],
        "concerns": [],
    }


def _mock_anthropic_response(payload: dict):
    """Build a fake Anthropic Messages response carrying a tool_use block."""
    block = MagicMock()
    block.type = "tool_use"
    block.name = "emit_plan"
    block.input = payload
    resp = MagicMock()
    resp.content = [block]
    return resp


def test_plan_from_brief_happy_path(tmp_path: Path):
    brief = tmp_path / "brief.md"
    brief.write_text("## Permissions\n- admin only on /admin\n", encoding="utf-8")
    fake_client = MagicMock()
    fake_client.messages.create.return_value = _mock_anthropic_response(_stub_planner_output())
    plan = plan_from_brief(
        client=fake_client,
        brief_path=brief,
        target_url="https://x.local",
        app_name_hint="Sample App",
        focus=None,
        model="claude-opus-4-7",
    )
    assert isinstance(plan, TestPlan)
    assert len(plan.personas) == 2
    assert plan.personas[0].pco_id == ""  # operator fills in later
    assert TestCategory.PERMISSIONS in plan.scenarios[1].test_for


def test_plan_rejects_missing_permissions_brief(tmp_path: Path):
    brief = tmp_path / "brief.md"
    brief.write_text("# App\nNo permissions section.", encoding="utf-8")
    fake_client = MagicMock()
    payload = _stub_planner_output()
    payload["concerns"] = ["BRIEF_LACKS_PERMISSIONS"]
    payload["personas"] = []
    payload["scenarios"] = []
    fake_client.messages.create.return_value = _mock_anthropic_response(payload)
    with pytest.raises(PlannerError, match="permissions"):
        plan_from_brief(
            client=fake_client, brief_path=brief, target_url="https://x.local",
            app_name_hint="x", focus=None, model="claude-opus-4-7",
        )


def test_focus_filter_drops_non_matching(tmp_path: Path):
    brief = tmp_path / "brief.md"
    brief.write_text("## Permissions\n- admin only", encoding="utf-8")
    fake_client = MagicMock()
    fake_client.messages.create.return_value = _mock_anthropic_response(_stub_planner_output())
    plan = plan_from_brief(
        client=fake_client, brief_path=brief, target_url="https://x.local",
        app_name_hint="x", focus="block_admin", model="claude-opus-4-7",
    )
    ids = {s.id for s in plan.scenarios}
    assert ids == {"s10_block_admin"}
```

- [ ] **Step 6: Run planner tests, expect ImportError**

- [ ] **Step 7: Implement `planner.py`**

Create `src/new_app_agent/planner.py`:

```python
"""Phase 1 — read a brief, call Claude, return a TestPlan."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any, Optional

import anthropic

from .models import (
    Concern,
    Persona,
    PlannerOutput,
    Scenario,
    TestPlan,
)


class PlannerError(RuntimeError):
    pass


_PLANNER_TOOL = {
    "name": "emit_plan",
    "description": "Emit the structured test plan.",
    "input_schema": PlannerOutput.model_json_schema(),
}


def _system_prompt() -> str:
    return (files("new_app_agent.prompts") / "planner_system.md").read_text(
        encoding="utf-8"
    )


def _extract_tool_input(response: Any) -> dict:
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == "emit_plan":
            return block.input
    raise PlannerError("planner did not produce a tool_use block")


def _user_prompt(brief_text: str, target_url: str, app_name_hint: str, focus: Optional[str]) -> str:
    focus_block = f"\n\nFocus filter (only include scenarios matching this): {focus}\n" if focus else ""
    return (
        f"App name: {app_name_hint}\n"
        f"Target URL: {target_url}\n"
        f"{focus_block}\n"
        f"--- BRIEF ---\n{brief_text}\n--- END BRIEF ---"
    )


def plan_from_brief(
    *,
    client: anthropic.Anthropic,
    brief_path: Path,
    target_url: str,
    app_name_hint: str,
    focus: Optional[str],
    model: str,
) -> TestPlan:
    brief_text = brief_path.read_text(encoding="utf-8")
    response = client.messages.create(
        model=model,
        max_tokens=4096,
        system=_system_prompt(),
        tools=[_PLANNER_TOOL],
        tool_choice={"type": "tool", "name": "emit_plan"},
        messages=[{"role": "user", "content": _user_prompt(brief_text, target_url, app_name_hint, focus)}],
    )
    raw = _extract_tool_input(response)
    output = PlannerOutput.model_validate(raw)

    if "BRIEF_LACKS_PERMISSIONS" in output.concerns:
        raise PlannerError(
            "Brief does not specify permissions. Add a permissions section and retry."
        )
    if not output.personas:
        raise PlannerError("Planner produced no personas.")
    if not output.scenarios:
        raise PlannerError("Planner produced no scenarios.")

    scenarios = output.scenarios
    if focus:
        focus_norm = focus.strip().lower()
        scenarios = [s for s in scenarios if focus_norm in s.id.lower() or focus_norm in s.title.lower()]
        if not scenarios:
            raise PlannerError(f"--focus '{focus}' matched no scenarios")

    return TestPlan(
        version=1,
        app=output.app,
        brief_path=str(brief_path),
        target_url=target_url,
        generated_at=datetime.now(timezone.utc),
        personas=[
            Persona(
                id=p.id,
                description=p.description,
                pco_id="",
                custom_fields=p.custom_fields,
            )
            for p in output.personas
        ],
        scenarios=[
            Scenario(
                id=s.id,
                title=s.title,
                persona=s.persona,
                test_for=s.test_for,
                expected_outcome=s.expected_outcome,
            )
            for s in scenarios
        ],
        concerns=[Concern(text=c) for c in output.concerns if c != "BRIEF_LACKS_PERMISSIONS"],
    )
```

- [ ] **Step 8: Make `prompts` a package**

Create `src/new_app_agent/prompts/__init__.py` (empty file). Required for `importlib.resources.files` to find the markdown.

- [ ] **Step 9: Run all planner tests**

```bash
uv run pytest tests/unit/test_planner.py tests/unit/test_yaml_io.py -v
```

Expected: all pass.

- [ ] **Step 10: Commit**

```bash
git add src/new_app_agent/planner.py src/new_app_agent/yaml_io.py src/new_app_agent/prompts/ tests/unit/test_planner.py tests/unit/test_yaml_io.py
git commit -m "feat: planner phase — brief to TestPlan via Claude tool-use"
```

---

### Task 10: Reporter templates (HTML + Markdown)

**Files:**
- Create: `src/new_app_agent/templates/__init__.py`
- Create: `src/new_app_agent/templates/report.html.j2`
- Create: `src/new_app_agent/templates/report.md.j2`
- Create: `src/new_app_agent/report_render.py`
- Create: `tests/unit/test_report_render.py`

Deterministic rendering. The Claude triage step produces a structured `ReportData`, which feeds these templates verbatim.

- [ ] **Step 1: Write a test that renders a simple report**

Create `tests/unit/test_report_render.py`:

```python
from datetime import datetime
from uuid import UUID

from new_app_agent.models import (
    AuthHealthResult,
    CleanupResult,
    Evidence,
    Finding,
    Persona,
    RunMetadata,
    RunResult,
    Scenario,
    ScenarioResult,
    ScenarioStatus,
    Severity,
    TestCategory,
    TestPlan,
)
from new_app_agent.report_render import ReportData, render_html, render_markdown


def _sample_run() -> RunResult:
    plan = TestPlan(
        version=1,
        app="BAP",
        brief_path="./brief.md",
        target_url="https://bap.luc.org",
        generated_at=datetime(2026, 5, 1, 14, 0, 0),
        personas=[Persona(id="admin", description="Admin", pco_id="123", custom_fields={})],
        scenarios=[
            Scenario(id="s01", title="x", persona="admin",
                     test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x"),
        ],
    )
    finding = Finding(
        severity=Severity.CRITICAL,
        category=TestCategory.UI_BREAKAGE,
        title="Submit crashed",
        description="500 on POST /submit",
        persona_id="admin",
        scenario_id="s01",
        evidence=Evidence(repro_steps=["Open /submit", "Click Save"]),
    )
    return RunResult(
        metadata=RunMetadata(
            run_id=UUID("00000000-0000-0000-0000-000000000001"),
            app="BAP",
            brief_path="./brief.md",
            target_url="https://bap.luc.org",
            started_at=datetime(2026, 5, 1, 14, 0, 0),
            finished_at=datetime(2026, 5, 1, 14, 4, 32),
            duration_seconds=272.0,
        ),
        auth_health=[AuthHealthResult(persona_id="admin", success=True)],
        scenario_results=[
            ScenarioResult(
                scenario_id="s01",
                status=ScenarioStatus.FAIL,
                summary="500 on submit",
                log=["navigate to /submit", "click Save", "got 500"],
                findings=[finding],
            )
        ],
        cleanup=CleanupResult(success=True, deleted_counts={"requests": 1}),
        plan=plan,
    )


def test_render_html_contains_summary_and_finding():
    data = ReportData.from_run(
        run=_sample_run(),
        executive_summary="Two critical issues block launch.",
    )
    html = render_html(data)
    assert "<html" in html.lower()
    assert "Submit crashed" in html
    assert "Two critical issues block launch." in html
    # PDF export button is wired up
    assert "window.print()" in html


def test_render_markdown_lists_findings():
    data = ReportData.from_run(
        run=_sample_run(),
        executive_summary="x",
    )
    md = render_markdown(data)
    assert "# BAP" in md
    assert "## Findings" in md
    assert "Submit crashed" in md
    assert "**CRITICAL**" in md
```

- [ ] **Step 2: Implement `report_render.py`**

Create `src/new_app_agent/report_render.py`:

```python
"""Deterministic HTML + Markdown rendering of run results."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from typing import Iterable

import jinja2

from .models import Finding, RunResult, Severity


def _env() -> jinja2.Environment:
    loader = jinja2.PackageLoader("new_app_agent", "templates")
    return jinja2.Environment(loader=loader, autoescape=jinja2.select_autoescape(["html"]))


@dataclass(frozen=True, slots=True)
class ReportData:
    run: RunResult
    executive_summary: str
    severity_counts: dict[str, int]

    @classmethod
    def from_run(cls, *, run: RunResult, executive_summary: str) -> "ReportData":
        c: Counter[str] = Counter()
        for sr in run.scenario_results:
            for f in sr.findings:
                c[f.severity.value] += 1
        counts = {s.value: c.get(s.value, 0) for s in Severity}
        return cls(run=run, executive_summary=executive_summary, severity_counts=counts)


def render_html(data: ReportData) -> str:
    return _env().get_template("report.html.j2").render(data=data)


def render_markdown(data: ReportData) -> str:
    return _env().get_template("report.md.j2").render(data=data)


def all_findings(run: RunResult) -> Iterable[Finding]:
    for sr in run.scenario_results:
        yield from sr.findings
```

- [ ] **Step 3: Write the markdown template**

Create `src/new_app_agent/templates/report.md.j2`:

```jinja
# {{ data.run.metadata.app }} — Pre-Launch QA Report

**Run ID:** {{ data.run.metadata.run_id }}
**Target:** {{ data.run.metadata.target_url }}
**Started:** {{ data.run.metadata.started_at }}
**Duration:** {{ "%.1f"|format(data.run.metadata.duration_seconds) }}s

## Status

- Critical: {{ data.severity_counts.critical }}
- High: {{ data.severity_counts.high }}
- Medium: {{ data.severity_counts.medium }}
- Low: {{ data.severity_counts.low }}

**Cleanup:** {% if data.run.cleanup.success %}✓ Complete{% else %}✗ FAILED — manual sweep required{% endif %}
**Auth health:** {% for ah in data.run.auth_health %}{{ ah.persona_id }}={% if ah.success %}✓{% else %}✗{% endif %} {% endfor %}

## Executive summary

{{ data.executive_summary }}

## Findings

{% for sr in data.run.scenario_results %}{% for f in sr.findings %}
### **{{ f.severity.value.upper() }}** — {{ f.title }}
- **Category:** {{ f.category.value }}
- **Persona:** {{ f.persona_id }}
- **Scenario:** {{ f.scenario_id }}

{{ f.description }}

{% if f.evidence.repro_steps %}**Repro:**
{% for step in f.evidence.repro_steps %}{{ loop.index }}. {{ step }}
{% endfor %}{% endif %}
{% if f.evidence.console_errors %}**Console errors:**
{% for e in f.evidence.console_errors %}- `{{ e }}`
{% endfor %}{% endif %}

---
{% endfor %}{% endfor %}

## Scenario log summary

{% for sr in data.run.scenario_results %}- **{{ sr.scenario_id }}**: {{ sr.status.value }} — {{ sr.summary }}
{% endfor %}
```

- [ ] **Step 4: Write the HTML template**

Create `src/new_app_agent/templates/report.html.j2`:

```jinja
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{ data.run.metadata.app }} — Pre-Launch QA Report</title>
<style>
  body { font-family: -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 1100px; color: #1a1a1a; padding: 0 1rem; }
  h1 { margin-top: 0; }
  .meta { color: #555; font-size: 0.9rem; }
  .status { display: flex; gap: 1rem; flex-wrap: wrap; margin: 1rem 0; }
  .pill { padding: 0.4rem 0.8rem; border-radius: 999px; background: #f3f3f3; font-size: 0.85rem; }
  .pill.critical { background: #fde2e2; color: #7a0d0d; }
  .pill.high     { background: #ffe6c2; color: #7a4500; }
  .pill.medium   { background: #fff4ce; color: #6a5400; }
  .pill.low      { background: #e6f0ff; color: #154080; }
  .summary { background: #f9f9fb; padding: 1rem; border-radius: 8px; }
  .filters { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 1.5rem 0; align-items: center; }
  .filters button { padding: 0.3rem 0.7rem; border: 1px solid #ccc; background: white; border-radius: 4px; cursor: pointer; }
  .filters button.active { background: #1a1a1a; color: white; border-color: #1a1a1a; }
  .filters input[type="search"] { padding: 0.3rem 0.6rem; border: 1px solid #ccc; border-radius: 4px; min-width: 240px; }
  details.finding { border: 1px solid #e3e3e3; border-radius: 6px; margin-bottom: 0.8rem; padding: 0.6rem 1rem; }
  details.finding summary { cursor: pointer; font-weight: 600; }
  details.finding[data-sev="critical"] { border-left: 5px solid #c0392b; }
  details.finding[data-sev="high"]     { border-left: 5px solid #e67e22; }
  details.finding[data-sev="medium"]   { border-left: 5px solid #d4ac0d; }
  details.finding[data-sev="low"]      { border-left: 5px solid #2980b9; }
  pre { background: #f3f3f3; padding: 0.6rem; border-radius: 4px; overflow-x: auto; }
  .scenario-log { color: #555; font-size: 0.85rem; }
  @media print {
    .filters, .copy-btn, .pdf-btn { display: none !important; }
    details.finding { break-inside: avoid; }
    details.finding[open] summary { font-weight: 700; }
    details.finding:not([open]) > * { display: revert !important; }
    details.finding > *:not(summary) { display: block !important; }
  }
</style>
</head>
<body>
  <h1>{{ data.run.metadata.app }} — Pre-Launch QA Report</h1>
  <div class="meta">
    Run {{ data.run.metadata.run_id }} | Target: {{ data.run.metadata.target_url }}
    | {{ data.run.metadata.started_at }} ({{ "%.1f"|format(data.run.metadata.duration_seconds) }}s)
  </div>
  <div class="status">
    <span class="pill critical">Critical: {{ data.severity_counts.critical }}</span>
    <span class="pill high">High: {{ data.severity_counts.high }}</span>
    <span class="pill medium">Medium: {{ data.severity_counts.medium }}</span>
    <span class="pill low">Low: {{ data.severity_counts.low }}</span>
    <span class="pill">Cleanup: {% if data.run.cleanup.success %}✓ Complete{% else %}✗ FAILED{% endif %}</span>
    <span class="pill">Auth: {% for ah in data.run.auth_health %}{{ ah.persona_id }}={% if ah.success %}✓{% else %}✗{% endif %} {% endfor %}</span>
  </div>
  <div class="summary">
    <h2>Executive summary</h2>
    <p>{{ data.executive_summary }}</p>
  </div>
  <div class="filters">
    <strong>Severity:</strong>
    <button class="active" data-filter="severity" data-value="all">All</button>
    <button data-filter="severity" data-value="critical">Critical</button>
    <button data-filter="severity" data-value="high">High</button>
    <button data-filter="severity" data-value="medium">Medium</button>
    <button data-filter="severity" data-value="low">Low</button>
    <strong>Category:</strong>
    <button class="active" data-filter="category" data-value="all">All</button>
    <button data-filter="category" data-value="ui_breakage">UI</button>
    <button data-filter="category" data-value="data_correctness">Data</button>
    <button data-filter="category" data-value="permissions">Permissions</button>
    <button data-filter="category" data-value="server_errors">Server</button>
    <input type="search" id="finding-search" placeholder="Search findings...">
    <button class="pdf-btn" onclick="window.print()">📄 Export to PDF</button>
  </div>
  <h2>Findings</h2>
  {% for sr in data.run.scenario_results %}{% for f in sr.findings %}
  <details class="finding"
           data-sev="{{ f.severity.value }}"
           data-cat="{{ f.category.value }}"
           data-persona="{{ f.persona_id }}"
           data-text="{{ (f.title ~ ' ' ~ f.description ~ ' ' ~ f.scenario_id)|lower }}">
    <summary>
      <span class="pill {{ f.severity.value }}">{{ f.severity.value.upper() }}</span>
      {{ f.title }}
      <span class="meta">— {{ f.category.value }} | {{ f.persona_id }} | {{ f.scenario_id }}</span>
    </summary>
    <p>{{ f.description }}</p>
    {% if f.evidence.screenshot_b64 %}
    <p><img src="data:image/png;base64,{{ f.evidence.screenshot_b64 }}" alt="screenshot" style="max-width: 100%;"></p>
    {% endif %}
    {% if f.evidence.repro_steps %}
    <h4>Reproduction</h4>
    <ol>{% for step in f.evidence.repro_steps %}<li>{{ step }}</li>{% endfor %}</ol>
    {% endif %}
    {% if f.evidence.console_errors %}
    <h4>Console errors</h4>
    <pre>{% for e in f.evidence.console_errors %}{{ e }}
{% endfor %}</pre>
    {% endif %}
    <details class="scenario-log">
      <summary>Show scenario log</summary>
      <pre>{% for line in sr.log %}{{ line }}
{% endfor %}</pre>
    </details>
  </details>
  {% endfor %}{% endfor %}
<script>
(function () {
  const findings = Array.from(document.querySelectorAll("details.finding"));
  const state = { severity: "all", category: "all" };
  const search = document.getElementById("finding-search");
  function apply() {
    const q = (search.value || "").toLowerCase();
    findings.forEach(f => {
      const sev = state.severity === "all" || f.dataset.sev === state.severity;
      const cat = state.category === "all" || f.dataset.cat === state.category;
      const txt = !q || f.dataset.text.includes(q);
      f.style.display = (sev && cat && txt) ? "" : "none";
    });
  }
  document.querySelectorAll(".filters button[data-filter]").forEach(b => {
    b.addEventListener("click", () => {
      const filter = b.dataset.filter;
      document.querySelectorAll(`.filters button[data-filter="${filter}"]`).forEach(x => x.classList.remove("active"));
      b.classList.add("active");
      state[filter] = b.dataset.value;
      apply();
    });
  });
  search.addEventListener("input", apply);
})();
</script>
</body>
</html>
```

- [ ] **Step 5: Make `templates` a package**

Create `src/new_app_agent/templates/__init__.py` (empty file).

- [ ] **Step 6: Run report tests**

```bash
uv run pytest tests/unit/test_report_render.py -v
```

Expected: 2 passed.

- [ ] **Step 7: Commit**

```bash
git add src/new_app_agent/report_render.py src/new_app_agent/templates/ tests/unit/test_report_render.py
git commit -m "feat: deterministic HTML/Markdown report rendering with PDF export"
```

---

### Task 11: Reporter — Claude triage call

**Files:**
- Create: `src/new_app_agent/reporter.py`
- Create: `src/new_app_agent/prompts/reporter_system.md`
- Create: `tests/unit/test_reporter.py`

The reporter uses Claude to (a) compute consolidated severity-aware narratives, (b) produce an executive summary. It does not generate HTML. Output goes through `report_render`.

- [ ] **Step 1: Write the reporter system prompt**

Create `src/new_app_agent/prompts/reporter_system.md`:

```markdown
You are a senior QA engineer summarizing the results of a pre-launch test run.

You will receive a JSON blob describing all findings, scenario logs, auth-health
results, and cleanup status.

Your job: produce a 2–3 paragraph executive summary in plain prose. Lead with
launch-blocking issues. Then call out anything notable that's not blocking.
End with a single sentence stating whether the app is ready to launch.

Tone: factual, terse, no marketing language. Refer to concrete scenario IDs.
Do NOT invent findings. Do NOT alter severities; that has already been done.

Output via the `emit_summary` tool, with the field `executive_summary` only.
```

- [ ] **Step 2: Write reporter tests**

Create `tests/unit/test_reporter.py`:

```python
from datetime import datetime
from unittest.mock import MagicMock
from uuid import UUID

from new_app_agent.models import (
    AuthHealthResult,
    CleanupResult,
    Finding,
    Persona,
    RunMetadata,
    RunResult,
    Scenario,
    ScenarioResult,
    ScenarioStatus,
    Severity,
    TestCategory,
    TestPlan,
)
from new_app_agent.reporter import generate_executive_summary


def _run() -> RunResult:
    plan = TestPlan(
        version=1, app="x", brief_path="./b.md", target_url="https://x.local",
        generated_at=datetime(2026, 5, 1, 14, 0, 0),
        personas=[Persona(id="a", description="a", pco_id="1", custom_fields={})],
        scenarios=[Scenario(id="s01", title="x", persona="a",
                            test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x")],
    )
    return RunResult(
        metadata=RunMetadata(run_id=UUID(int=1), app="x", brief_path="./b.md",
                             target_url="https://x.local",
                             started_at=datetime(2026, 5, 1, 14, 0, 0),
                             finished_at=datetime(2026, 5, 1, 14, 1, 0),
                             duration_seconds=60.0),
        auth_health=[AuthHealthResult(persona_id="a", success=True)],
        scenario_results=[ScenarioResult(scenario_id="s01", status=ScenarioStatus.PASS,
                                         summary="ok", log=[], findings=[])],
        cleanup=CleanupResult(success=True, deleted_counts={}),
        plan=plan,
    )


def _stub_response(text: str):
    block = MagicMock()
    block.type = "tool_use"
    block.name = "emit_summary"
    block.input = {"executive_summary": text}
    resp = MagicMock()
    resp.content = [block]
    return resp


def test_generate_executive_summary_calls_claude_and_returns_text():
    client = MagicMock()
    client.messages.create.return_value = _stub_response("All clear.")
    summary = generate_executive_summary(
        client=client, run=_run(), model="claude-opus-4-7"
    )
    assert summary == "All clear."
    client.messages.create.assert_called_once()


def test_generate_executive_summary_falls_back_when_malformed():
    client = MagicMock()
    bad = MagicMock()
    bad.content = []  # no tool_use block
    client.messages.create.return_value = bad
    summary = generate_executive_summary(
        client=client, run=_run(), model="claude-opus-4-7"
    )
    # Falls back to a deterministic stub rather than raising.
    assert "summary unavailable" in summary.lower()
```

- [ ] **Step 3: Implement `reporter.py`**

Create `src/new_app_agent/reporter.py`:

```python
"""Phase 3 — Claude-driven executive summary; deterministic rendering elsewhere."""

from __future__ import annotations

import logging
from importlib.resources import files

import anthropic
from pydantic import BaseModel, ConfigDict

from .models import RunResult

log = logging.getLogger(__name__)


class _SummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    executive_summary: str


_TOOL = {
    "name": "emit_summary",
    "description": "Emit the executive summary.",
    "input_schema": _SummaryOut.model_json_schema(),
}


def _system() -> str:
    return (files("new_app_agent.prompts") / "reporter_system.md").read_text(
        encoding="utf-8"
    )


def generate_executive_summary(
    *, client: anthropic.Anthropic, run: RunResult, model: str
) -> str:
    payload = run.model_dump_json()
    try:
        resp = client.messages.create(
            model=model,
            max_tokens=1024,
            system=_system(),
            tools=[_TOOL],
            tool_choice={"type": "tool", "name": "emit_summary"},
            messages=[{"role": "user", "content": payload}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use" and block.name == "emit_summary":
                out = _SummaryOut.model_validate(block.input)
                return out.executive_summary
    except Exception as e:  # pragma: no cover — defensive
        log.warning("reporter Claude call failed: %s", e)
    return "Summary unavailable — see findings list below."
```

- [ ] **Step 4: Run reporter tests**

```bash
uv run pytest tests/unit/test_reporter.py -v
```

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/reporter.py src/new_app_agent/prompts/reporter_system.md tests/unit/test_reporter.py
git commit -m "feat: reporter Claude call for executive summary"
```

---

### M2 checkpoint

Stop for review. At this point the agent can convert a brief into a YAML plan and convert a `RunResult` into a polished HTML/MD report — the bookend phases are complete. The middle (Phase 2 execution) is the rest of the work.

```bash
uv run pytest -v
```

---

## Milestone 3 — Executor & End-to-End

### Task 12: PCO auth + persona setup

**Files:**
- Create: `src/new_app_agent/pco_auth.py`
- Create: `tests/integration/test_pco_auth_fixture.py`

Real PCO OAuth requires an external app registration and is exercised against real apps. For the agent's automated test suite we exercise the *flow shape* against the fixture app's `/login?as=` endpoint, which sets a session cookie. The same `PersonaSession` object is what the executor consumes regardless of which login path was used.

- [ ] **Step 1: Write integration test against fixture app**

Create `tests/integration/test_pco_auth_fixture.py`:

```python
import os
import threading
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest
import uvicorn

os.environ.setdefault("TEST_MODE_HMAC_SECRET", "test-secret")

from new_app_agent.pco_auth import (  # noqa: E402
    PersonaCredential,
    PersonaSession,
    fixture_login,
)
from tests.fixtures.fixture_app.main import app  # noqa: E402


@contextmanager
def _running_app(port: int):
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    # Wait for server up.
    for _ in range(50):
        try:
            httpx.get(f"http://127.0.0.1:{port}/")
            break
        except Exception:
            time.sleep(0.1)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_fixture_login_returns_storage_state():
    with _running_app(8765) as base:
        cred = PersonaCredential(persona_id="applicant", login_as="u_applicant")
        session = fixture_login(base_url=base, credential=cred)
        assert isinstance(session, PersonaSession)
        assert session.persona_id == "applicant"
        assert "fixture_session=u_applicant" in session.storage_state_json
```

- [ ] **Step 2: Implement `pco_auth.py`**

Create `src/new_app_agent/pco_auth.py`:

```python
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
```

- [ ] **Step 3: Run auth integration test**

```bash
uv run pytest tests/integration/test_pco_auth_fixture.py -v
```

Expected: 1 passed.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/pco_auth.py tests/integration/test_pco_auth_fixture.py
git commit -m "feat: persona auth (real PCO OAuth + fixture shortcut)"
```

---

### Task 13: Wire browser tools as Anthropic tool definitions

**Files:**
- Create: `src/new_app_agent/executor_tools.py`
- Create: `tests/unit/test_executor_tools.py`

The executor sub-agent uses Claude's tool-use API. We need the tool **schemas** (declared to Claude) and the **dispatch** (mapping tool calls to `BrowserSession` methods + finding/end calls).

- [ ] **Step 1: Implement tool definitions**

Create `src/new_app_agent/executor_tools.py`:

```python
"""Anthropic tool definitions + dispatch for executor sub-agents."""

from __future__ import annotations

import base64
from typing import Any

from .browser_tools import BrowserSession
from .models import Evidence, Finding, Severity, TestCategory


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "browser_navigate",
        "description": "Navigate to a URL.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_observe",
        "description": "Get a structured snapshot of the current page.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "browser_click",
        "description": "Click an interactive element by its id from the most recent observation.",
        "input_schema": {
            "type": "object",
            "properties": {"element_id": {"type": "integer"}},
            "required": ["element_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_fill",
        "description": "Fill an input element by id with a string value.",
        "input_schema": {
            "type": "object",
            "properties": {
                "element_id": {"type": "integer"},
                "value": {"type": "string"},
            },
            "required": ["element_id", "value"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_screenshot",
        "description": "Take a screenshot of the current page; returned as base64.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "record_finding",
        "description": "Record a finding about a defect or unexpected behavior.",
        "input_schema": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": [s.value for s in Severity]},
                "category": {"type": "string", "enum": [c.value for c in TestCategory]},
                "title": {"type": "string"},
                "description": {"type": "string"},
                "include_screenshot": {"type": "boolean", "default": False},
                "repro_steps": {"type": "array", "items": {"type": "string"}, "default": []},
            },
            "required": ["severity", "category", "title", "description"],
            "additionalProperties": False,
        },
    },
    {
        "name": "end_scenario",
        "description": "Terminate the scenario with a final status and one-line summary.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["pass", "fail", "inconclusive"]},
                "summary": {"type": "string"},
            },
            "required": ["status", "summary"],
            "additionalProperties": False,
        },
    },
]


class _Done(Exception):
    """Raised when end_scenario is called; carries the final status + summary."""
    def __init__(self, status: str, summary: str):
        self.status = status
        self.summary = summary


class ToolDispatcher:
    """Executes tool calls from a Claude tool-use loop and accumulates state."""

    def __init__(
        self, *, session: BrowserSession, persona_id: str, scenario_id: str
    ) -> None:
        self.session = session
        self.persona_id = persona_id
        self.scenario_id = scenario_id
        self.findings: list[Finding] = []
        self.log: list[str] = []

    def dispatch(self, name: str, args: dict[str, Any]) -> Any:
        self.log.append(f"{name}({args})")
        method = getattr(self, f"_{name}", None)
        if method is None:
            return {"error": f"unknown tool: {name}"}
        try:
            return method(**args)
        except _Done:
            raise
        except Exception as e:  # tool-level error returned to Claude for self-correction
            return {"error": f"{type(e).__name__}: {e}"}

    def _browser_navigate(self, url: str):
        self.session.navigate(url)
        return {"ok": True, "url": self.session.page.url}

    def _browser_observe(self):
        return self.session.observe()

    def _browser_click(self, element_id: int):
        self.session.click(element_id)
        return {"ok": True}

    def _browser_fill(self, element_id: int, value: str):
        self.session.fill(element_id, value)
        return {"ok": True}

    def _browser_screenshot(self):
        png = self.session.screenshot()
        return {"screenshot_b64": base64.b64encode(png).decode("ascii")}

    def _record_finding(
        self,
        *,
        severity: str,
        category: str,
        title: str,
        description: str,
        include_screenshot: bool = False,
        repro_steps: list[str] | None = None,
    ):
        ev = Evidence(
            screenshot_b64=base64.b64encode(self.session.screenshot()).decode("ascii")
            if include_screenshot
            else None,
            console_errors=list(self.session.observe()["console_errors"]),
            network_errors=list(self.session.observe()["network_errors"]),
            repro_steps=list(repro_steps or []),
        )
        f = Finding(
            severity=Severity(severity),
            category=TestCategory(category),
            title=title,
            description=description,
            persona_id=self.persona_id,
            scenario_id=self.scenario_id,
            evidence=ev,
        )
        self.findings.append(f)
        return {"ok": True}

    def _end_scenario(self, *, status: str, summary: str):
        raise _Done(status, summary)
```

- [ ] **Step 2: Write unit tests for dispatcher**

Create `tests/unit/test_executor_tools.py`:

```python
from unittest.mock import MagicMock

import pytest

from new_app_agent.executor_tools import _Done, ToolDispatcher


def _stub_session():
    s = MagicMock()
    s.observe.return_value = {"console_errors": [], "network_errors": []}
    s.screenshot.return_value = b"\x89PNGfake"
    s.page.url = "https://x.local/"
    return s


def test_dispatch_unknown_tool_returns_error():
    d = ToolDispatcher(session=_stub_session(), persona_id="a", scenario_id="s01")
    out = d.dispatch("does_not_exist", {})
    assert "error" in out


def test_record_finding_appends():
    d = ToolDispatcher(session=_stub_session(), persona_id="a", scenario_id="s01")
    d.dispatch("record_finding", {
        "severity": "high", "category": "ui_breakage",
        "title": "x", "description": "y",
    })
    assert len(d.findings) == 1


def test_end_scenario_raises_done():
    d = ToolDispatcher(session=_stub_session(), persona_id="a", scenario_id="s01")
    with pytest.raises(_Done) as ei:
        d.dispatch("end_scenario", {"status": "pass", "summary": "ok"})
    assert ei.value.status == "pass"


def test_tool_error_returned_for_self_correction():
    sess = _stub_session()
    sess.click.side_effect = ValueError("element_id 99 not found")
    d = ToolDispatcher(session=sess, persona_id="a", scenario_id="s01")
    out = d.dispatch("browser_click", {"element_id": 99})
    assert "ValueError" in out["error"]
```

- [ ] **Step 3: Run tests**

```bash
uv run pytest tests/unit/test_executor_tools.py -v
```

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/executor_tools.py tests/unit/test_executor_tools.py
git commit -m "feat: executor tool definitions + dispatcher"
```

---

### Task 14: Executor — sub-agent loop

**Files:**
- Create: `src/new_app_agent/executor.py`
- Create: `src/new_app_agent/prompts/executor_system.md`
- Create: `tests/unit/test_executor.py`

The executor orchestrates Phase 2: auth health check, per-scenario sub-agent loop, cleanup at end.

- [ ] **Step 1: Write the executor system prompt**

Create `src/new_app_agent/prompts/executor_system.md`:

```markdown
You are a methodical pre-launch QA tester for an internal church app.

You will be given ONE scenario to verify. Drive a real browser session via
the tools provided. Observe the page, take actions, verify expected outcomes.

## Procedure

1. Start with `browser_observe` to see the current page state.
2. Take small actions (click, fill, navigate). After each action, observe again.
3. Compare actual behavior to the scenario's expected_outcome.
4. When you find a defect: call `record_finding` with severity, category, a
   short title, and a precise description.
5. When the scenario is complete (or you cannot make progress), call
   `end_scenario` with status:
   - `pass` — observed behavior matches the expected outcome
   - `fail` — observed behavior contradicts the expected outcome (a defect was found)
   - `inconclusive` — you couldn't determine the answer (e.g., timeout, broken UI prevents progress)

## Rules

- If `browser_observe()` shows console errors or 4xx/5xx network errors that
  the user would actually hit during this scenario, record them as findings.
- Do NOT navigate to URLs unrelated to the scenario.
- Prefer specific titles ("Submit button has no click handler") over vague
  ones ("Form is broken").
- Severity guide:
  - critical: blocks usage, data loss, permission boundary breached
  - high: a key flow doesn't work
  - medium: minor flow broken or noticeable defect
  - low: cosmetic / polish

## Stop conditions

- Call `end_scenario` exactly once. After that, stop.
- If you make 3 consecutive tool errors, call `end_scenario` with `inconclusive`.
```

- [ ] **Step 2: Write unit tests with a mocked Anthropic client**

Create `tests/unit/test_executor.py`:

```python
from unittest.mock import MagicMock, patch
from datetime import datetime

import pytest

from new_app_agent.executor import run_scenario
from new_app_agent.models import (
    Persona,
    Scenario,
    ScenarioStatus,
    TestCategory,
    TestPlan,
)


def _scenario():
    return Scenario(
        id="s01",
        title="Applicant submits a request",
        persona="applicant",
        test_for=[TestCategory.DATA_CORRECTNESS],
        expected_outcome="Record persists",
    )


def _persona():
    return Persona(id="applicant", description="x", pco_id="u1", custom_fields={})


def _make_anthropic_response(blocks):
    resp = MagicMock()
    resp.content = blocks
    resp.stop_reason = "tool_use"
    return resp


def _tool_use_block(name: str, args: dict, tu_id: str = "tu_1"):
    b = MagicMock()
    b.type = "tool_use"
    b.name = name
    b.input = args
    b.id = tu_id
    return b


def _text_block(text: str):
    b = MagicMock()
    b.type = "text"
    b.text = text
    return b


def test_run_scenario_pass(monkeypatch):
    """Sub-agent calls observe then end_scenario(pass)."""
    fake_client = MagicMock()
    # First turn: tool_use observe.
    obs_resp = _make_anthropic_response([_tool_use_block("browser_observe", {}, "t1")])
    # Second turn: tool_use end_scenario(pass).
    end_resp = _make_anthropic_response([
        _tool_use_block("end_scenario", {"status": "pass", "summary": "ok"}, "t2")
    ])
    fake_client.messages.create.side_effect = [obs_resp, end_resp]

    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }

    result = run_scenario(
        client=fake_client,
        scenario=_scenario(),
        persona=_persona(),
        target_url="https://x.local",
        brief_text="brief",
        session=fake_session,
        model="claude-sonnet-4-6",
    )
    assert result.status == ScenarioStatus.PASS
    assert result.summary == "ok"


def test_run_scenario_records_finding_then_fails(monkeypatch):
    fake_client = MagicMock()
    finding_call = _tool_use_block(
        "record_finding",
        {"severity": "critical", "category": "ui_breakage",
         "title": "x", "description": "y"},
        "t1",
    )
    end_call = _tool_use_block(
        "end_scenario", {"status": "fail", "summary": "broken"}, "t2"
    )
    fake_client.messages.create.side_effect = [
        _make_anthropic_response([finding_call]),
        _make_anthropic_response([end_call]),
    ]
    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }
    fake_session.screenshot.return_value = b"\x89PNGfake"

    result = run_scenario(
        client=fake_client, scenario=_scenario(), persona=_persona(),
        target_url="https://x.local", brief_text="b", session=fake_session,
        model="claude-sonnet-4-6",
    )
    assert result.status == ScenarioStatus.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].title == "x"


def test_run_scenario_inconclusive_after_max_tool_errors(monkeypatch):
    """If Claude keeps making errors, scenario eventually goes inconclusive."""
    # Use a low max-iterations cap to avoid spending tokens; the real cap is 50.
    fake_client = MagicMock()
    bad = _tool_use_block("does_not_exist", {}, "t1")
    fake_client.messages.create.return_value = _make_anthropic_response([bad])
    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }
    result = run_scenario(
        client=fake_client, scenario=_scenario(), persona=_persona(),
        target_url="https://x.local", brief_text="b", session=fake_session,
        model="claude-sonnet-4-6", max_iterations=5,
    )
    assert result.status == ScenarioStatus.INCONCLUSIVE
```

- [ ] **Step 3: Implement `executor.py`**

Create `src/new_app_agent/executor.py`:

```python
"""Phase 2 — per-scenario Claude tool-use loop."""

from __future__ import annotations

import logging
import signal
from contextlib import contextmanager
from importlib.resources import files
from typing import Any, Iterable, Optional
from uuid import UUID

import anthropic

from .browser_tools import BrowserSession
from .executor_tools import TOOL_DEFINITIONS, ToolDispatcher, _Done
from .hmac_signing import build_test_mode_headers
from .models import (
    AuthHealthResult,
    CleanupResult,
    Persona,
    Scenario,
    ScenarioResult,
    ScenarioStatus,
    TestPlan,
)
from .pco_auth import (
    AuthError,
    PersonaCredential,
    PersonaSession,
    fixture_login,
    real_pco_oauth_login,
)
from .test_mode_client import TestModeClient

log = logging.getLogger(__name__)
DEFAULT_MAX_ITERATIONS = 50
DEFAULT_SCENARIO_TIMEOUT_S = 300


def _executor_system() -> str:
    return (files("new_app_agent.prompts") / "executor_system.md").read_text(
        encoding="utf-8"
    )


def _user_prompt(scenario: Scenario, persona: Persona, target_url: str, brief_text: str) -> str:
    return (
        f"# Scenario\n"
        f"id: {scenario.id}\n"
        f"title: {scenario.title}\n"
        f"persona: {persona.id} ({persona.description})\n"
        f"test_for: {[t.value for t in scenario.test_for]}\n"
        f"expected_outcome: {scenario.expected_outcome}\n\n"
        f"# Target URL\n{target_url}\n\n"
        f"# Brief excerpt\n{brief_text[:8000]}\n\n"
        f"Begin by calling browser_navigate to the target URL, then browser_observe."
    )


@contextmanager
def _scenario_timeout(seconds: int):
    """Linux-only signal-based timeout. On Windows this is a no-op (acceptable for now)."""
    if seconds <= 0 or not hasattr(signal, "SIGALRM"):
        yield
        return
    def _raise(signum, frame):
        raise TimeoutError(f"scenario exceeded {seconds}s")
    prev = signal.signal(signal.SIGALRM, _raise)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, prev)


def run_scenario(
    *,
    client: anthropic.Anthropic,
    scenario: Scenario,
    persona: Persona,
    target_url: str,
    brief_text: str,
    session: BrowserSession,
    model: str,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    timeout_seconds: int = DEFAULT_SCENARIO_TIMEOUT_S,
) -> ScenarioResult:
    dispatcher = ToolDispatcher(
        session=session, persona_id=persona.id, scenario_id=scenario.id
    )
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": _user_prompt(scenario, persona, target_url, brief_text)}
    ]
    consecutive_errors = 0
    final_status = ScenarioStatus.INCONCLUSIVE
    final_summary = "scenario did not call end_scenario"

    try:
        with _scenario_timeout(timeout_seconds):
            for _ in range(max_iterations):
                resp = client.messages.create(
                    model=model,
                    max_tokens=4096,
                    system=_executor_system(),
                    tools=TOOL_DEFINITIONS,
                    messages=messages,
                )
                tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
                # Append assistant message verbatim (mocks return MagicMock; build a serialisable shape).
                messages.append({"role": "assistant", "content": [
                    {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
                    for b in tool_uses
                ]})
                if not tool_uses:
                    final_summary = "model emitted no tool calls"
                    break
                tool_results = []
                for b in tool_uses:
                    try:
                        out = dispatcher.dispatch(b.name, b.input)
                        tool_results.append({
                            "type": "tool_result", "tool_use_id": b.id,
                            "content": _safe_json(out),
                        })
                        if isinstance(out, dict) and "error" in out:
                            consecutive_errors += 1
                        else:
                            consecutive_errors = 0
                    except _Done as done:
                        final_status = ScenarioStatus(done.status)
                        final_summary = done.summary
                        return ScenarioResult(
                            scenario_id=scenario.id,
                            status=final_status,
                            summary=final_summary,
                            log=dispatcher.log,
                            findings=dispatcher.findings,
                        )
                messages.append({"role": "user", "content": tool_results})
                if consecutive_errors >= 3:
                    final_summary = "aborted after 3 consecutive tool errors"
                    break
    except TimeoutError:
        final_summary = f"scenario timed out after {timeout_seconds}s"

    return ScenarioResult(
        scenario_id=scenario.id,
        status=final_status,
        summary=final_summary,
        log=dispatcher.log,
        findings=dispatcher.findings,
    )


def _safe_json(value: Any) -> str:
    import json
    try:
        return json.dumps(value, default=str)
    except Exception:
        return json.dumps({"error": "unserialisable result"})


# -------- Auth + cleanup orchestration --------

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
            if cred.login_as is not None:
                sess = fixture_login(base_url=plan.target_url, credential=cred)
            else:
                sess = real_pco_oauth_login(app_login_url=plan.target_url, credential=cred)
            sessions[p.id] = sess
            results.append(AuthHealthResult(persona_id=p.id, success=True))
        except (AuthError, Exception) as e:  # noqa: BLE001
            results.append(AuthHealthResult(persona_id=p.id, success=False, error=str(e)))
    return results, sessions


def cleanup_run(*, base_url: str, secret: str, run_id: UUID) -> CleanupResult:
    try:
        with TestModeClient(base_url=base_url, secret=secret, run_id=run_id) as c:
            deleted = c.cleanup()
            remaining = c.status_live_test_records()
        if remaining != 0:
            return CleanupResult(
                success=False, deleted_counts=deleted,
                error=f"{remaining} test records remain after cleanup",
            )
        return CleanupResult(success=True, deleted_counts=deleted)
    except Exception as e:  # noqa: BLE001
        return CleanupResult(success=False, error=f"cleanup failed: {e}")
```

- [ ] **Step 4: Run executor tests**

```bash
uv run pytest tests/unit/test_executor.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/new_app_agent/executor.py src/new_app_agent/prompts/executor_system.md tests/unit/test_executor.py
git commit -m "feat: executor sub-agent loop with auth + cleanup orchestration"
```

---

### Task 15: CLI orchestration

**Files:**
- Create: `src/new_app_agent/cli.py`
- Create: `tests/unit/test_cli.py`

The CLI ties everything together: `plan` and `execute` subcommands.

- [ ] **Step 1: Write CLI tests using Click's `CliRunner`**

Create `tests/unit/test_cli.py`:

```python
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from new_app_agent.cli import main


def test_help():
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "plan" in result.output
    assert "execute" in result.output


def test_plan_command_invokes_planner(tmp_path, monkeypatch):
    brief = tmp_path / "brief.md"
    brief.write_text("## Permissions\n- admin only", encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("TEST_MODE_HMAC_SECRET", "shh")
    plan_path = tmp_path / "test-plan.yaml"

    fake_plan = MagicMock()
    fake_plan.personas = []
    fake_plan.scenarios = []
    fake_plan.concerns = []

    with patch("new_app_agent.cli.plan_from_brief", return_value=fake_plan) as p, \
         patch("new_app_agent.cli.dump_plan") as d, \
         patch("new_app_agent.cli.anthropic.Anthropic"):
        runner = CliRunner()
        result = runner.invoke(main, [
            "plan",
            "--brief", str(brief),
            "--url", "https://x.local",
            "--out", str(plan_path),
        ])
    assert result.exit_code == 0, result.output
    p.assert_called_once()
    d.assert_called_once()
```

- [ ] **Step 2: Implement `cli.py`**

Create `src/new_app_agent/cli.py`:

```python
"""new-app-agent CLI entry point."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import uuid4

import anthropic
import click

from .config import Config, ConfigError
from .executor import auth_health_check, cleanup_run, run_scenario
from .browser_tools import BrowserSession
from .hmac_signing import build_test_mode_headers
from .models import RunMetadata, RunResult, ScenarioResult, ScenarioStatus
from .pco_auth import PersonaCredential
from .planner import plan_from_brief, PlannerError
from .report_render import ReportData, render_html, render_markdown
from .reporter import generate_executive_summary
from .yaml_io import dump_plan, load_plan

log = logging.getLogger("new_app_agent")


@click.group()
@click.option("--verbose", is_flag=True, help="Enable verbose logging.")
def main(verbose: bool):
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )


@main.command("plan")
@click.option("--brief", "brief_path", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
@click.option("--url", "target_url", required=True)
@click.option("--out", "out_path", type=click.Path(dir_okay=False, path_type=Path), default=Path("./test-plan.yaml"))
@click.option("--focus", default=None)
@click.option("--app-name", default=None, help="App name hint (defaults to brief filename)")
@click.option("--overwrite", is_flag=True)
def plan_cmd(brief_path: Path, target_url: str, out_path: Path, focus: Optional[str], app_name: Optional[str], overwrite: bool):
    """Phase 1 — generate a YAML test plan from a brief."""
    cfg = _config_or_die()
    if out_path.exists() and not overwrite:
        click.echo(f"{out_path} exists. Pass --overwrite to regenerate.", err=True)
        sys.exit(2)
    client = anthropic.Anthropic(api_key=cfg.anthropic_api_key)
    try:
        plan = plan_from_brief(
            client=client,
            brief_path=brief_path,
            target_url=target_url,
            app_name_hint=app_name or brief_path.stem,
            focus=focus,
            model=cfg.claude_model,
        )
    except PlannerError as e:
        click.echo(f"Planner error: {e}", err=True)
        sys.exit(2)
    dump_plan(plan, out_path)
    click.echo(f"Wrote {out_path} with {len(plan.personas)} personas and {len(plan.scenarios)} scenarios.")
    click.echo("Next: create the test PCO accounts listed in the plan, fill in the pco_id values, then run `new-app-agent execute`.")


@main.command("execute")
@click.option("--plan", "plan_path", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=Path("./test-plan.yaml"))
@click.option("--brief", "brief_path", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
@click.option("--out-prefix", "out_prefix", default=None, help="Output filename prefix (default: findings-<app>-<ts>)")
@click.option("--headed/--headless", default=False)
@click.option("--fixture", is_flag=True, help="Treat personas as fixture-app logins (use login_as).")
def execute_cmd(plan_path: Path, brief_path: Path, out_prefix: Optional[str], headed: bool, fixture: bool):
    """Phase 2+3 — execute scenarios and emit a report."""
    cfg = _config_or_die()
    plan = load_plan(plan_path)
    if any(not p.pco_id for p in plan.personas):
        click.echo("Some personas have empty pco_id. Fill them in before running.", err=True)
        sys.exit(2)
    brief_text = brief_path.read_text(encoding="utf-8")

    run_id = uuid4()
    started = datetime.now(timezone.utc)
    started_perf = time.perf_counter()

    # Pre-run sanity check: status must be 0.
    pre_status = _pre_run_status(plan.target_url, cfg.test_mode_hmac_secret, run_id)
    if pre_status > 0:
        click.echo(f"Aborting: {pre_status} orphaned test records on the target. Manually clean and retry.", err=True)
        sys.exit(2)

    # Build credentials.
    creds: dict[str, PersonaCredential] = {}
    for p in plan.personas:
        if fixture:
            creds[p.id] = PersonaCredential(persona_id=p.id, login_as=p.pco_id)
        else:
            creds[p.id] = PersonaCredential(
                persona_id=p.id,
                pco_email=os.environ.get(f"PCO_EMAIL_{p.id.upper()}"),
                pco_password=os.environ.get(f"PCO_PASSWORD_{p.id.upper()}"),
            )

    # Auth health check.
    auth_results, sessions = auth_health_check(plan=plan, credentials=creds)

    client = anthropic.Anthropic(api_key=cfg.anthropic_api_key)
    scenario_results: list[ScenarioResult] = []
    for scenario in plan.scenarios:
        persona = next((p for p in plan.personas if p.id == scenario.persona), None)
        if persona is None or persona.id not in sessions:
            scenario_results.append(ScenarioResult(
                scenario_id=scenario.id,
                status=ScenarioStatus.INCONCLUSIVE,
                summary=f"persona {scenario.persona} unavailable (auth failed)",
            ))
            continue
        # Per-scenario headers must reflect the persona's pco_id.
        per_persona_headers = build_test_mode_headers(
            secret=cfg.test_mode_hmac_secret,
            user_id=persona.pco_id,
            run_id=str(run_id),
        )
        with BrowserSession(
            headless=not headed,
            extra_headers=per_persona_headers,
            storage_state=_storage_state_to_path(sessions[persona.id].storage_state_json),
        ) as sess:
            result = run_scenario(
                client=client,
                scenario=scenario,
                persona=persona,
                target_url=plan.target_url,
                brief_text=brief_text,
                session=sess,
                model=cfg.executor_model,
            )
        scenario_results.append(result)

    cleanup = cleanup_run(
        base_url=plan.target_url, secret=cfg.test_mode_hmac_secret, run_id=run_id
    )
    finished = datetime.now(timezone.utc)
    duration = time.perf_counter() - started_perf
    metadata = RunMetadata(
        run_id=run_id, app=plan.app, brief_path=str(brief_path),
        target_url=plan.target_url, started_at=started, finished_at=finished,
        duration_seconds=duration,
    )
    run = RunResult(
        metadata=metadata, auth_health=auth_results,
        scenario_results=scenario_results, cleanup=cleanup, plan=plan,
    )
    summary = generate_executive_summary(client=client, run=run, model=cfg.reporter_model)
    data = ReportData.from_run(run=run, executive_summary=summary)

    prefix = out_prefix or f"findings-{plan.app.lower().replace(' ', '_')}-{started:%Y-%m-%d-%H%M}"
    html_path = Path(f"{prefix}.html")
    md_path = Path(f"{prefix}.md")
    html_path.write_text(render_html(data), encoding="utf-8")
    md_path.write_text(render_markdown(data), encoding="utf-8")
    click.echo(f"Wrote {html_path} and {md_path}.")


# -------- helpers --------

def _config_or_die() -> Config:
    try:
        return Config.from_env()
    except ConfigError as e:
        click.echo(str(e), err=True)
        sys.exit(2)


def _pre_run_status(target_url: str, secret: str, run_id) -> int:
    from .test_mode_client import TestModeClient
    try:
        with TestModeClient(base_url=target_url, secret=secret, run_id=run_id) as c:
            return c.status_live_test_records()
    except Exception:
        return 0  # fail-open: don't block on a status endpoint blip


def _storage_state_to_path(state_json: str) -> str:
    import tempfile, os as _os
    fd, p = tempfile.mkstemp(suffix=".json", prefix="storage_state_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(state_json)
    return p
```

- [ ] **Step 2.5: Replace `plan` and `execute` registrations**

The Click decorators above already register the subcommands. Verify with:

```bash
uv run new-app-agent --help
```

Expected: shows `plan` and `execute`.

- [ ] **Step 3: Run CLI unit tests**

```bash
uv run pytest tests/unit/test_cli.py -v
```

Expected: 2 passed.

- [ ] **Step 4: Commit**

```bash
git add src/new_app_agent/cli.py tests/unit/test_cli.py
git commit -m "feat: CLI commands (plan, execute) wiring all phases"
```

---

### Task 16: End-to-end integration test against the fixture app

**Files:**
- Create: `tests/integration/test_e2e_fixture.py`
- Create: `tests/integration/conftest.py`

This test runs the entire pipeline against the fixture app. Anthropic calls are mocked using a recorded sequence of tool-use turns; the goal is to verify wiring (auth → scenario execution → cleanup → report generation), not to test Claude's reasoning.

- [ ] **Step 1: Write the conftest with a running-fixture fixture**

Create `tests/integration/conftest.py`:

```python
import os
import threading
import time
from contextlib import contextmanager

import httpx
import pytest
import uvicorn


@pytest.fixture
def fixture_app_url():
    os.environ.setdefault("TEST_MODE_HMAC_SECRET", "test-secret")
    from tests.fixtures.fixture_app.main import app  # late import: env var first
    config = uvicorn.Config(app, host="127.0.0.1", port=8771, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            httpx.get("http://127.0.0.1:8771/")
            break
        except Exception:
            time.sleep(0.05)
    try:
        yield "http://127.0.0.1:8771"
    finally:
        server.should_exit = True
        thread.join(timeout=3)
```

- [ ] **Step 2: Write the e2e test**

Create `tests/integration/test_e2e_fixture.py`:

```python
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
import yaml

from click.testing import CliRunner

from new_app_agent.cli import main


def _make_anthropic_response(blocks):
    resp = MagicMock()
    resp.content = blocks
    resp.stop_reason = "tool_use"
    return resp


def _tu(name: str, args: dict, tu_id: str = "tu_1"):
    b = MagicMock()
    b.type = "tool_use"
    b.name = name
    b.input = args
    b.id = tu_id
    return b


@pytest.fixture
def planner_response():
    return _make_anthropic_response([_tu("emit_plan", {
        "app": "Fixture App",
        "personas": [
            {"id": "applicant", "description": "Applicant", "custom_fields": {"role": "applicant"}},
            {"id": "admin", "description": "Admin", "custom_fields": {"role": "admin"}},
        ],
        "scenarios": [
            {"id": "s01_create_request", "title": "Applicant creates a request",
             "persona": "applicant", "test_for": ["data_correctness"],
             "expected_outcome": "Request is created and visible at /requests/<id>"},
        ],
        "concerns": [],
    })])


@pytest.fixture
def scenario_responses():
    # The executor sub-agent: just call end_scenario(pass) immediately.
    return [
        _make_anthropic_response([_tu(
            "end_scenario", {"status": "pass", "summary": "smoke pass"}, "tu_end"
        )])
    ]


@pytest.fixture
def reporter_response():
    return _make_anthropic_response([_tu(
        "emit_summary", {"executive_summary": "Smoke run passed."}, "tu_sum"
    )])


def test_plan_then_execute_against_fixture(
    fixture_app_url, planner_response, scenario_responses, reporter_response, tmp_path, monkeypatch
):
    brief = Path("tests/fixtures/briefs/fixture-app-brief.md").read_text(encoding="utf-8")
    brief_path = tmp_path / "brief.md"
    brief_path.write_text(brief, encoding="utf-8")
    plan_path = tmp_path / "test-plan.yaml"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("TEST_MODE_HMAC_SECRET", "test-secret")

    # First: run plan with mocked Claude.
    fake_client = MagicMock()
    fake_client.messages.create.return_value = planner_response
    with patch("new_app_agent.cli.anthropic.Anthropic", return_value=fake_client):
        runner = CliRunner()
        r = runner.invoke(main, [
            "plan",
            "--brief", str(brief_path),
            "--url", fixture_app_url,
            "--out", str(plan_path),
        ])
    assert r.exit_code == 0, r.output
    assert plan_path.exists()

    # Edit plan to fill in pco_id with login_as values.
    raw = yaml.safe_load(plan_path.read_text())
    for p in raw["personas"]:
        p["pco_id"] = "u_" + p["id"]  # u_applicant / u_admin
    plan_path.write_text(yaml.safe_dump(raw, sort_keys=False))

    # Second: run execute with mocked Claude (planner+scenario+reporter responses).
    monkeypatch.chdir(tmp_path)
    out_prefix = "findings-fixture"
    fake_client2 = MagicMock()
    fake_client2.messages.create.side_effect = [*scenario_responses, reporter_response]
    with patch("new_app_agent.cli.anthropic.Anthropic", return_value=fake_client2):
        r = runner.invoke(main, [
            "execute",
            "--plan", str(plan_path),
            "--brief", str(brief_path),
            "--out-prefix", out_prefix,
            "--fixture",
        ])
    assert r.exit_code == 0, r.output
    html = (tmp_path / f"{out_prefix}.html").read_text(encoding="utf-8")
    assert "Fixture App" in html
    assert "Smoke run passed." in html
```

- [ ] **Step 3: Run e2e test**

```bash
uv run pytest tests/integration/test_e2e_fixture.py -v
```

Expected: 1 passed. Note: this test launches a Uvicorn server and a real headless Chromium; expect ~10–20 seconds.

- [ ] **Step 4: Run the full test suite**

```bash
uv run pytest -v
```

Expected: all tests pass (~25 total).

- [ ] **Step 5: Commit**

```bash
git add tests/integration/test_e2e_fixture.py tests/integration/conftest.py
git commit -m "test: end-to-end integration against fixture app"
```

---

### Task 17: README and operator documentation

**Files:**
- Modify: `README.md`
- Create: `docs/retrofit-checklist.md`

- [ ] **Step 1: Replace `README.md` with full operator documentation**

Replace `README.md`:

```markdown
# new-app-agent

Pre-launch functional QA agent for Linked UP Church apps. Reads a technical brief,
plans a test pass, runs the app through Playwright with Claude-driven scenarios,
and produces a self-contained HTML report.

See [design spec](docs/superpowers/specs/2026-05-01-pre-launch-qa-agent-design.md)
for full architecture.

## Setup

```bash
uv sync
uv run playwright install chromium
```

Set environment variables:

```bash
export ANTHROPIC_API_KEY=sk-ant-...
export TEST_MODE_HMAC_SECRET=<shared with target app>
```

For real PCO OAuth (skip when running against the fixture app), per persona:

```bash
export PCO_EMAIL_APPLICANT=test-applicant@church.org
export PCO_PASSWORD_APPLICANT=...
# and so on per persona id
```

## Workflow

### 1. Retrofit the target app

Implement the [Tier-1 retrofit checklist](docs/retrofit-checklist.md) in the
target app. Estimated half-day to a day per app. The fixture app under
`tests/fixtures/fixture_app/` is a reference implementation.

### 2. Plan

```bash
uv run new-app-agent plan \
  --brief ./bap-brief.md \
  --url https://bap.luc.org \
  --out ./bap-plan.yaml
```

Review the YAML plan. Edit/add/remove scenarios as needed. Then create the
PCO test accounts listed in `personas:` and fill in their `pco_id` values.

### 3. Execute

```bash
uv run new-app-agent execute \
  --plan ./bap-plan.yaml \
  --brief ./bap-brief.md
```

A few flags worth knowing:

- `--headed` — show the browser instead of running headless. Useful for debugging.
- `--out-prefix` — override the output filename (default `findings-<app>-<ts>`).
- `--fixture` — for tests against the fixture app, treat `pco_id` as a `login_as`
  value rather than driving real PCO OAuth.

Outputs are written to `./findings-<app>-<timestamp>.{html,md}` and a sibling
`-screenshots/` folder.

## Failure modes

| What you'll see | What it means |
|---|---|
| `Brief does not specify permissions...` | Add a Permissions section to the brief. |
| `Aborting: N orphaned test records...` | A previous run's cleanup didn't complete. Investigate / sweep manually. |
| `cleanup failed: ...` | The cleanup endpoint returned an error. Check app logs. |
| Auth health: persona=✗ | OAuth login broke for that persona. Verify credentials, then re-run. |

## Project layout

- `src/new_app_agent/` — agent source
- `tests/fixtures/fixture_app/` — reference implementation of the test-mode contract
- `tests/unit/` — fast unit tests
- `tests/integration/` — slower tests using Playwright + a running fixture app
- `docs/superpowers/specs/` — design specs
- `docs/superpowers/plans/` — implementation plans
- `docs/retrofit-checklist.md` — per-app retrofit instructions

## Running the test suite

```bash
uv run pytest -v
```
```

- [ ] **Step 2: Write the retrofit checklist doc**

Create `docs/retrofit-checklist.md`:

```markdown
# Per-app retrofit checklist (Tier 1)

Implement these in every app the agent will test. Reference implementation
lives in `tests/fixtures/fixture_app/`. See section 3 of the
[design spec](superpowers/specs/2026-05-01-pre-launch-qa-agent-design.md)
for full rationale.

Estimated effort per app: **half a day to a day**.

1. ☐ **Schema:** add `is_test BOOLEAN DEFAULT FALSE` and
   `test_run_id UUID NULL` to every table the app writes user data to.
2. ☐ **Auth middleware:** verify the `X-Test-Mode-Signature` HMAC over
   `test_mode|user_id|run_id|timestamp`, reject if invalid or timestamp
   older than 60s. Silently drop the test-mode headers on failure (no
   error response — gives an attacker no signal).
3. ☐ **Identity override:** when test-mode verifies, hydrate the user
   from `X-Test-User-Id` instead of the session.
4. ☐ **Notification suppression:** centralize all outbound dispatch
   (email/Slack/SMS/webhook) into a single helper; skip dispatch when
   test mode is active.
5. ☐ **PCO write suppression:** centralize all PCO write calls; no-op
   when test mode is active.
6. ☐ **ORM `create` hook:** when test mode is active in the request
   context, set `is_test=true` and `test_run_id=<run_id>` on every new
   record automatically.
7. ☐ **Cleanup endpoint:** `POST /admin/test/cleanup` deletes everything
   matching the request's `test_run_id`. Returns
   `{ deleted: { table_name: count, ... } }`.
8. ☐ **Status endpoint:** `GET /admin/test/status` returns
   `{ live_test_records: <count> }` for any in-progress run.
9. ☐ **Audit logging:** every test-mode request is logged with run_id,
   user_id, source IP, request path.

## Tier-2 (deferred — required for the regression agent)

These items are NOT required for pre-launch testing but should be added
when the app graduates to being tested by the regression agent:

- Audit every read query for a `WHERE is_test = false` filter.
- Scheduled fallback cleanup job (sweeps orphaned `is_test=true` records >24h old).
- One-test-run-at-a-time concurrency lock.
- `GET /admin/test/inspect` endpoint exposing raw record JSON for an in-progress run.
- Filter PCO test accounts out of any "all staff" listings in app UIs.
```

- [ ] **Step 3: Verify docs render correctly (smoke check)**

Open `README.md` and `docs/retrofit-checklist.md` in your editor; confirm formatting reads cleanly. No automated test for prose, but the build must pass:

```bash
uv run pytest -v
```

- [ ] **Step 4: Final commit**

```bash
git add README.md docs/retrofit-checklist.md
git commit -m "docs: operator README and per-app retrofit checklist"
```

- [ ] **Step 5: Push**

```bash
git push
```

---

## M3 checkpoint — feature-complete v1

At this point the agent is feature-complete for v1:

- `uv run new-app-agent plan` reads a brief and emits `test-plan.yaml`.
- `uv run new-app-agent execute` runs scenarios and writes a self-contained HTML report (with PDF export button) and a markdown sidecar.
- The full test suite passes (`uv run pytest -v`).
- The fixture app demonstrates the test-mode contract end-to-end.

### What to do first against a real LUC app

1. Pick the smallest/simplest LUC app as a pilot. Implement the Tier-1 retrofit checklist on it. Verify each item against the fixture app reference.
2. Generate a plan against the pilot app; review it carefully.
3. Create 2–3 dedicated PCO test accounts (e.g., `[TEST] Applicant`, `[TEST] Admin`).
4. Run `execute --headed` once so you can watch the agent work; this builds trust.
5. Iterate on the brief or scenarios as you find places the agent's plan was off.

### Out of scope for v1, possible v2 work

- Parallel scenario execution (currently sequential).
- Real PCO OAuth login flow tuning per actual app integration shape.
- `GET /admin/test/inspect` data verification path (Tier 2).
- Cross-browser (Firefox / WebKit).
- Accessibility audit hooks.
- CI integration.
- The separate **regression agent** (own design pass + plan).
