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
