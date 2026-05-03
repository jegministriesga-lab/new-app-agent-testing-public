"""Deterministic HTML + Markdown rendering of run results."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Union

import jinja2

from .models import Finding, RunResult, ScenarioStatus, Severity
from .reporter import ExecutiveSummary


def _env() -> jinja2.Environment:
    loader = jinja2.PackageLoader("new_app_agent", "templates")
    return jinja2.Environment(loader=loader, autoescape=jinja2.select_autoescape(["html"]))


@dataclass(frozen=True, slots=True)
class RunQuality:
    """Coverage/health stats derived purely from RunResult — no LLM involved."""
    total_scenarios: int
    by_status: dict[str, int]  # pass/fail/inconclusive counts
    coverage_pct: float  # (pass + fail) / total — 0.0 if no scenarios
    auth_pass: int
    auth_fail: int
    cleanup_ok: bool


@dataclass(frozen=True, slots=True)
class ScenarioRow:
    """One row per scenario for the per-scenario results table."""
    id: str
    title: str
    persona: str
    expected_outcome: str
    status: str  # pass | fail | inconclusive
    summary: str
    finding_counts: dict[str, int]  # severity → count for this scenario


@dataclass(frozen=True, slots=True)
class ReportData:
    run: RunResult
    executive_summary: ExecutiveSummary
    severity_counts: dict[str, int]
    quality: RunQuality
    scenario_rows: list[ScenarioRow]

    @classmethod
    def from_run(
        cls,
        *,
        run: RunResult,
        executive_summary: Union[ExecutiveSummary, str],
    ) -> "ReportData":
        # Backward compat: if a caller still hands us a bare string, wrap it.
        if isinstance(executive_summary, str):
            executive_summary = ExecutiveSummary(
                headline=executive_summary[:200],
                launch_decision="NEEDS RE-RUN",
                decision_rationale="Legacy plain-text summary; structured fields unavailable.",
            )

        c: Counter[str] = Counter()
        for sr in run.scenario_results:
            for f in sr.findings:
                c[f.severity.value] += 1
        counts = {s.value: c.get(s.value, 0) for s in Severity}

        status_c: Counter[str] = Counter(
            sr.status.value for sr in run.scenario_results
        )
        by_status = {s.value: status_c.get(s.value, 0) for s in ScenarioStatus}
        total = len(run.scenario_results)
        decisive = status_c.get("pass", 0) + status_c.get("fail", 0)
        coverage = (decisive / total) if total else 0.0
        auth_pass = sum(1 for ah in run.auth_health if ah.success)
        auth_fail = sum(1 for ah in run.auth_health if not ah.success)
        quality = RunQuality(
            total_scenarios=total,
            by_status=by_status,
            coverage_pct=coverage,
            auth_pass=auth_pass,
            auth_fail=auth_fail,
            cleanup_ok=run.cleanup.success if run.cleanup else False,
        )
        # Build per-scenario rows. Plan provides title/persona/expected_outcome;
        # ScenarioResult provides the run-time status/summary/findings.
        plan_by_id = {s.id: s for s in run.plan.scenarios} if run.plan else {}
        rows: list[ScenarioRow] = []
        # First, every scenario the plan declared (so a scenario that didn't
        # even start still shows up — currently scenario_results is one-per-run
        # so this branch is mostly defensive).
        seen: set[str] = set()
        for sr in run.scenario_results:
            seen.add(sr.scenario_id)
            spec = plan_by_id.get(sr.scenario_id)
            sev_c: Counter[str] = Counter(f.severity.value for f in sr.findings)
            rows.append(ScenarioRow(
                id=sr.scenario_id,
                title=spec.title if spec else sr.scenario_id,
                persona=spec.persona if spec else "",
                expected_outcome=spec.expected_outcome if spec else "",
                status=sr.status.value,
                summary=sr.summary,
                finding_counts={s.value: sev_c.get(s.value, 0) for s in Severity},
            ))
        # Append any planned scenarios that never produced a ScenarioResult
        # (shouldn't happen with current runner but is harmless if it does).
        for spec in (run.plan.scenarios if run.plan else []):
            if spec.id in seen:
                continue
            rows.append(ScenarioRow(
                id=spec.id,
                title=spec.title,
                persona=spec.persona,
                expected_outcome=spec.expected_outcome,
                status="inconclusive",
                summary="scenario was planned but did not execute",
                finding_counts={s.value: 0 for s in Severity},
            ))

        return cls(
            run=run,
            executive_summary=executive_summary,
            severity_counts=counts,
            quality=quality,
            scenario_rows=rows,
        )


def render_html(data: ReportData) -> str:
    return _env().get_template("report.html.j2").render(data=data)


def render_markdown(data: ReportData) -> str:
    return _env().get_template("report.md.j2").render(data=data)


def all_findings(run: RunResult) -> Iterable[Finding]:
    for sr in run.scenario_results:
        yield from sr.findings
