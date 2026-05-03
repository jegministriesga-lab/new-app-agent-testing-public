"""Phase 2 — per-scenario Claude tool-use loop."""

from __future__ import annotations

import logging
import time
from importlib.resources import files
from typing import Any, Optional, TYPE_CHECKING
from uuid import UUID

import anthropic

from .browser_tools import BrowserSession
from .executor_tools import TOOL_DEFINITIONS, ToolDispatcher, _Done
from .models import (
    AuthHealthResult,
    CleanupResult,
    Persona,
    Scenario,
    ScenarioResult,
    ScenarioStatus,
    TestPlan,
)
from .auth_providers import AUTH_PROVIDERS, AuthError, PersonaSession
from .pco_auth import PersonaCredential  # legacy shape, still used here
from .test_mode_client import TestModeClient
from .ui.events import (
    _emit_sync,
    CleanupEvent,
    PhaseEvent,
    ScenarioEndEvent,
    ScenarioStartEvent,
    ToolCallEvent,
)

if TYPE_CHECKING:
    from .ui.events import EventEmitter

log = logging.getLogger(__name__)
DEFAULT_MAX_ITERATIONS = 50
DEFAULT_SCENARIO_TIMEOUT_S = 300


def _executor_system() -> str:
    return (files("new_app_agent.prompts") / "executor_system.md").read_text(
        encoding="utf-8"
    )


def _brief_block(brief_text: str) -> str:
    """Stable across all scenarios in a run — cacheable prefix of the user message."""
    return f"# Brief excerpt\n{brief_text[:8000]}"


def _scenario_block(scenario: Scenario, persona: Persona, target_url: str) -> str:
    """Varies per scenario — must NOT be inside the cached prefix."""
    return (
        f"# Scenario\n"
        f"id: {scenario.id}\n"
        f"title: {scenario.title}\n"
        f"persona: {persona.id} ({persona.description})\n"
        f"test_for: {[t.value for t in scenario.test_for]}\n"
        f"expected_outcome: {scenario.expected_outcome}\n\n"
        f"# Target URL\n{target_url}\n\n"
        f"Begin by calling browser_navigate to the target URL, then browser_observe."
    )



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
    event_emitter: "Optional[EventEmitter]" = None,
) -> ScenarioResult:
    dispatcher = ToolDispatcher(
        session=session, persona_id=persona.id, scenario_id=scenario.id
    )
    _emit_sync(event_emitter, ScenarioStartEvent(scenario_id=scenario.id, title=scenario.title))
    # Structure the first user message with the brief as a cacheable prefix
    # block followed by the scenario-specific block. Combined with cache_control
    # on system + tools, this means iterations 2..N of any scenario in the run
    # only pay full input-token cost on conversation deltas, not the brief or
    # tools schema. ~80% input-token reduction in steady state.
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": [
            {"type": "text", "text": _brief_block(brief_text), "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": _scenario_block(scenario, persona, target_url)},
        ]}
    ]
    # Build cached system + tools once per scenario (cheap; the cache survives
    # across scenarios in the same run via the 5-min TTL).
    system_blocks = [{
        "type": "text",
        "text": _executor_system(),
        "cache_control": {"type": "ephemeral"},
    }]
    cached_tools = [
        *TOOL_DEFINITIONS[:-1],
        {**TOOL_DEFINITIONS[-1], "cache_control": {"type": "ephemeral"}},
    ]
    consecutive_errors = 0
    final_status = ScenarioStatus.INCONCLUSIVE
    final_summary = "scenario did not call end_scenario"

    deadline = time.monotonic() + timeout_seconds if timeout_seconds > 0 else None
    # Loop-detection: track the last few (tool_name, args_json) signatures.
    # Three identical calls in a row means the page isn't advancing and the
    # model is spinning — abort to save tokens and wall time.
    import json as _json
    recent_calls: list[str] = []
    LOOP_DETECT_THRESHOLD = 3

    for _ in range(max_iterations):
        if deadline is not None and time.monotonic() > deadline:
            final_summary = f"scenario timed out after {timeout_seconds}s"
            break
        resp = client.messages.create(
            model=model,
            max_tokens=4096,
            system=system_blocks,
            tools=cached_tools,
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
        # Loop-detection: signature of this turn's tool calls.
        try:
            signature = _json.dumps(
                [(b.name, dict(b.input)) for b in tool_uses], sort_keys=True, default=str
            )
        except Exception:  # noqa: BLE001
            signature = ""
        recent_calls.append(signature)
        recent_calls = recent_calls[-LOOP_DETECT_THRESHOLD:]
        if (
            signature
            and len(recent_calls) >= LOOP_DETECT_THRESHOLD
            and all(s == signature for s in recent_calls)
        ):
            final_summary = (
                f"aborted: model repeated the same tool call "
                f"{LOOP_DETECT_THRESHOLD}x in a row without progress "
                f"(signature: {signature[:120]})"
            )
            break
        tool_results = []
        for b in tool_uses:
            try:
                out = dispatcher.dispatch(b.name, b.input)
                _emit_sync(event_emitter, ToolCallEvent(scenario_id=scenario.id, tool=b.name, args=dict(b.input)))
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
                _emit_sync(event_emitter, ScenarioEndEvent(
                    scenario_id=scenario.id, status=final_status.value, summary=final_summary
                ))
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

    _emit_sync(event_emitter, ScenarioEndEvent(
        scenario_id=scenario.id, status=final_status.value, summary=final_summary
    ))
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
    *,
    plan: TestPlan,
    credentials: dict[str, PersonaCredential],
    event_emitter: "Optional[EventEmitter]" = None,
) -> tuple[list[AuthHealthResult], dict[str, PersonaSession]]:
    results: list[AuthHealthResult] = []
    sessions: dict[str, PersonaSession] = {}
    for p in plan.personas:
        _emit_sync(event_emitter, PhaseEvent(phase="auth_health_check", message=f"checking {p.id}"))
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


def cleanup_run(
    *,
    base_url: str,
    secret: str,
    run_id: UUID,
    path_prefix: str = "",
    actor_user_id: str = "",
    event_emitter: "Optional[EventEmitter]" = None,
) -> CleanupResult:
    try:
        with TestModeClient(base_url=base_url, secret=secret, run_id=run_id, path_prefix=path_prefix) as c:
            deleted = c.cleanup(user_id=actor_user_id)
            remaining = c.status_live_test_records(user_id=actor_user_id)
        if remaining != 0:
            cleanup = CleanupResult(
                success=False, deleted_counts=deleted,
                error=f"{remaining} test records remain after cleanup",
            )
            _emit_sync(event_emitter, CleanupEvent(success=cleanup.success, deleted=cleanup.deleted_counts, error=cleanup.error))
            return cleanup
        cleanup = CleanupResult(success=True, deleted_counts=deleted)
        _emit_sync(event_emitter, CleanupEvent(success=cleanup.success, deleted=cleanup.deleted_counts, error=cleanup.error))
        return cleanup
    except Exception as e:  # noqa: BLE001
        cleanup = CleanupResult(success=False, error=f"cleanup failed: {e}")
        _emit_sync(event_emitter, CleanupEvent(success=False, deleted={}, error=cleanup.error))
        return cleanup
