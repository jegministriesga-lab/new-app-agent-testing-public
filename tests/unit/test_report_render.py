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
