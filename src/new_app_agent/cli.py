"""new-app-agent CLI entry point."""

from __future__ import annotations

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
from .models import CleanupResult, RunMetadata, RunResult, ScenarioResult, ScenarioStatus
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
    cleanup: CleanupResult = CleanupResult(success=False, error="execute did not reach cleanup")
    created_state_files: list[str] = []

    def _storage_state_to_path_local(state_json: str) -> str:
        import tempfile
        fd, p = tempfile.mkstemp(suffix=".json", prefix="storage_state_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(state_json)
        created_state_files.append(p)
        return p

    try:
        for scenario in plan.scenarios:
            persona = next((p for p in plan.personas if p.id == scenario.persona), None)
            if persona is None or persona.id not in sessions:
                scenario_results.append(ScenarioResult(
                    scenario_id=scenario.id,
                    status=ScenarioStatus.INCONCLUSIVE,
                    summary=f"persona {scenario.persona} unavailable (auth failed)",
                ))
                continue
            with BrowserSession(
                headless=not headed,
                secret=cfg.test_mode_hmac_secret,
                user_id=persona.pco_id,
                run_id=str(run_id),
                storage_state=_storage_state_to_path_local(sessions[persona.id].storage_state_json),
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
    finally:
        cleanup = cleanup_run(
            base_url=plan.target_url, secret=cfg.test_mode_hmac_secret, run_id=run_id,
        )
        click.echo(f"Cleanup: {'OK' if cleanup.success else 'FAILED — ' + (cleanup.error or '')}")
        for path in created_state_files:
            try:
                os.unlink(path)
            except OSError:
                pass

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


from .ui.cli import ui_cmd

main.add_command(ui_cmd)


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


