"""Pydantic models for plans, findings, and run results."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TestCategory(str, Enum):
    UI_BREAKAGE = "ui_breakage"
    DATA_CORRECTNESS = "data_correctness"
    PERMISSIONS = "permissions"
    SERVER_ERRORS = "server_errors"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ScenarioStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"


class Persona(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str
    pco_id: str = ""
    custom_fields: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError("persona id must be a slug (alphanumeric, _, -)")
        return v


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    persona: str  # references Persona.id
    test_for: list[TestCategory] = Field(min_length=1)
    expected_outcome: str


class Concern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


class TestPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    app: str
    brief_path: str
    target_url: str
    generated_at: datetime
    personas: list[Persona]
    scenarios: list[Scenario]
    concerns: list[Concern] = Field(default_factory=list)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screenshot_b64: Optional[str] = None
    console_errors: list[str] = Field(default_factory=list)
    network_errors: list[str] = Field(default_factory=list)
    repro_steps: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Severity
    category: TestCategory
    title: str
    description: str
    persona_id: str
    scenario_id: str
    evidence: Evidence = Field(default_factory=Evidence)


class AuthHealthResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona_id: str
    success: bool
    error: Optional[str] = None


class CleanupResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    success: bool
    deleted_counts: dict[str, int] = Field(default_factory=dict)
    error: Optional[str] = None


class RunMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    app: str
    brief_path: str
    target_url: str
    started_at: datetime
    finished_at: datetime
    duration_seconds: float


class ScenarioResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    status: ScenarioStatus
    summary: str
    log: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class RunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metadata: RunMetadata
    auth_health: list[AuthHealthResult]
    scenario_results: list[ScenarioResult]
    cleanup: CleanupResult
    plan: TestPlan
