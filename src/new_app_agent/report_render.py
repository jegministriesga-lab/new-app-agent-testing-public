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
