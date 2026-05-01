import pytest
from datetime import datetime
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
    PlannerOutput,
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


def test_persona_id_rejects_digits_only():
    with pytest.raises(ValidationError):
        Persona(id="123", description="x", custom_fields={})


def test_persona_id_rejects_leading_digit():
    with pytest.raises(ValidationError):
        Persona(id="1abc", description="x", custom_fields={})


def test_scenario_id_must_be_slug():
    with pytest.raises(ValidationError):
        Scenario(
            id="not a slug!",
            title="x",
            persona="admin",
            test_for=[TestCategory.UI_BREAKAGE],
            expected_outcome="x",
        )


def test_scenario_id_rejects_leading_digit():
    with pytest.raises(ValidationError):
        Scenario(
            id="01_first",  # starts with a digit
            title="x",
            persona="admin",
            test_for=[TestCategory.UI_BREAKAGE],
            expected_outcome="x",
        )


def test_test_plan_rejects_empty_personas():
    with pytest.raises(ValidationError):
        TestPlan(
            version=1,
            app="x",
            brief_path="./b.md",
            target_url="https://x.local",
            generated_at=datetime(2026, 5, 1, 14, 0, 0),
            personas=[],  # empty
            scenarios=[
                Scenario(id="s01", title="x", persona="a",
                         test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x")
            ],
        )


def test_test_plan_rejects_empty_scenarios():
    with pytest.raises(ValidationError):
        TestPlan(
            version=1,
            app="x",
            brief_path="./b.md",
            target_url="https://x.local",
            generated_at=datetime(2026, 5, 1, 14, 0, 0),
            personas=[Persona(id="admin", description="x", custom_fields={})],
            scenarios=[],  # empty
        )


def test_planner_output_json_schema_has_required_fields():
    schema = PlannerOutput.model_json_schema()
    assert schema["type"] == "object"
    assert "app" in schema["required"]
    assert "personas" in schema["required"]
    assert "scenarios" in schema["required"]
