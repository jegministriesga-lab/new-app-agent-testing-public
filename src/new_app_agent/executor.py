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
