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
