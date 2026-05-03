"""Coroutine factories that drive plan/execute against the agent."""

from __future__ import annotations

import asyncio
import concurrent.futures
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
from ..throttle import ThrottledAnthropic, default_rate_cap


async def _run_in_fresh_thread(func, /, *args, **kwargs):
    """Run a sync function in a brand-new thread, then tear it down.

    Unlike asyncio.to_thread (which reuses workers from a shared pool),
    this gives the call a thread that has never seen sync_playwright,
    avoiding the 'Sync API inside the asyncio loop' error that triggers
    when Playwright's per-thread loop state survives between calls.
    """
    loop = asyncio.get_event_loop()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return await loop.run_in_executor(ex, lambda: func(*args, **kwargs))


def make_plan_runner(
    *, app: AppConfig, anthropic_key: str, model: str, focus: Optional[str],
    artifacts: RunArtifacts,
):
    async def runner(*, run_id: UUID, emitter: EventEmitter, cancel_flag: asyncio.Event):
        # max_retries=8 catches transient 429 spikes the throttle didn't
        # predict; the throttle below proactively spreads input-token
        # usage across the rolling 60s window so we don't NEED the
        # retries in steady state.
        raw = anthropic.Anthropic(api_key=anthropic_key, max_retries=8)
        client = ThrottledAnthropic(raw, tokens_per_minute=default_rate_cap())
        await emitter.emit(PhaseEvent(phase="planning", message=f"reading {Path(app.brief_path).name}"))
        plan = await asyncio.to_thread(
            plan_from_brief,
            client=client,
            brief_path=Path(app.brief_path),
            target_url=app.url,
            app_name_hint=app.name,
            focus=focus,
            model=model,
            event_emitter=emitter,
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
        # max_retries=8 catches transient 429 spikes the throttle didn't
        # predict; the throttle below proactively spreads input-token
        # usage across the rolling 60s window so we don't NEED the
        # retries in steady state.
        raw = anthropic.Anthropic(api_key=anthropic_key, max_retries=8)
        client = ThrottledAnthropic(raw, tokens_per_minute=default_rate_cap())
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
                sess = await _run_in_fresh_thread(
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
            storage_path = _storage_state_to_path(sessions[persona.id].storage_state_json, run_id)
            def _run_one(scenario=scenario, persona=persona, storage_path=storage_path):
                with BrowserSession(
                    headless=True,
                    secret=hmac_secret,
                    user_id=persona.pco_id,
                    run_id=str(run_id),
                    storage_state=storage_path,
                ) as sess:
                    return run_scenario(
                        client=client,
                        scenario=scenario,
                        persona=persona,
                        target_url=app.url,
                        brief_text=brief_text,
                        session=sess,
                        model=executor_model,
                        event_emitter=emitter,
                    )
            try:
                result = await _run_in_fresh_thread(_run_one)
            except Exception as e:  # noqa: BLE001
                result = ScenarioResult(
                    scenario_id=scenario.id,
                    status=ScenarioStatus.INCONCLUSIVE,
                    summary=f"scenario raised: {type(e).__name__}: {e}"[:300],
                )
            scenario_results.append(result)

        cleanup_actor = next(
            (p.pco_id for p in plan.personas if p.pco_id), ""
        )
        cleanup = await asyncio.to_thread(
            cleanup_run, base_url=app.url, secret=hmac_secret, run_id=run_id,
            path_prefix=app.test_mode_path_prefix,
            actor_user_id=cleanup_actor,
            event_emitter=emitter,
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
            generate_executive_summary, client=client, run=run, model=reporter_model,
            event_emitter=emitter,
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
