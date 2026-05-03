"""On-disk persistence of run plans, findings, and metadata."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import UUID

from ..models import RunResult


class RunArtifacts:
    def __init__(self, base_dir: Path) -> None:
        self._base = Path(base_dir) / "runs"
        self._base.mkdir(parents=True, exist_ok=True)

    def run_dir(self, *, app_id: str, run_id: UUID) -> Path:
        return self._base / app_id / str(run_id)

    def ensure_run_dir(self, *, app_id: str, run_id: UUID) -> Path:
        d = self.run_dir(app_id=app_id, run_id=run_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / "screenshots").mkdir(exist_ok=True)
        return d

    def save_plan_yaml(self, app_id: str, run_id: UUID, *, yaml_text: str) -> Path:
        d = self.ensure_run_dir(app_id=app_id, run_id=run_id)
        path = d / "plan.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return path

    def save_run(self, app_id: str, run: RunResult, *, html: str, md: str) -> Path:
        d = self.ensure_run_dir(app_id=app_id, run_id=run.metadata.run_id)
        (d / "findings.html").write_text(html, encoding="utf-8")
        (d / "findings.md").write_text(md, encoding="utf-8")
        c: Counter[str] = Counter()
        for sr in run.scenario_results:
            for f in sr.findings:
                c[f.severity.value] += 1
        meta = {
            "run_id": str(run.metadata.run_id),
            "app_id": app_id,
            "started_at": run.metadata.started_at.isoformat(),
            "finished_at": run.metadata.finished_at.isoformat(),
            "status": "completed",
            "severity_counts": {k: c.get(k, 0) for k in ("critical", "high", "medium", "low")},
            "scenario_count": len(run.scenario_results),
            "duration_seconds": run.metadata.duration_seconds,
            "report_html_path": "findings.html",
            "report_md_path": "findings.md",
        }
        (d / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return d

    def save_partial_run(
        self, app_id: str, run_id: UUID, *, status: str, started_at: datetime,
        finished_at: datetime, error: str | None = None,
    ) -> Path:
        d = self.ensure_run_dir(app_id=app_id, run_id=run_id)
        meta = {
            "run_id": str(run_id),
            "app_id": app_id,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "status": status,
            "severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "scenario_count": 0,
            "duration_seconds": (finished_at - started_at).total_seconds(),
            "error": error,
        }
        (d / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return d

    def load_run_meta(self, app_id: str, run_id: UUID) -> dict:
        d = self.run_dir(app_id=app_id, run_id=run_id)
        return json.loads((d / "run.json").read_text(encoding="utf-8"))

    def list_runs(self, app_id: str) -> list[dict]:
        app_dir = self._base / app_id
        if not app_dir.exists():
            return []
        out: list[dict] = []
        for run_dir in sorted(app_dir.iterdir(), reverse=True):
            meta = run_dir / "run.json"
            if meta.exists():
                out.append(json.loads(meta.read_text(encoding="utf-8")))
        return out

    def list_saved_plans(self, app_id: str) -> list[dict]:
        """Return plan-only runs (plan.yaml exists, run.json does not)."""
        app_dir = self._base / app_id
        if not app_dir.exists():
            return []
        import yaml  # local import — only needed here
        out: list[dict] = []
        for run_dir in sorted(app_dir.iterdir(), reverse=True):
            plan_path = run_dir / "plan.yaml"
            run_json = run_dir / "run.json"
            if not plan_path.exists() or run_json.exists():
                continue
            try:
                data = yaml.safe_load(plan_path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                continue
            out.append({
                "run_id": run_dir.name,
                "app_id": app_id,
                "generated_at": data.get("generated_at"),
                "persona_count": len(data.get("personas") or []),
                "scenario_count": len(data.get("scenarios") or []),
            })
        return out
