"""Filesystem layout for run data.

Each run gets its own directory under ``data/runs/<run_id>/`` containing:

- ``plan.json``      — the plan the planner generated
- ``audit.jsonl``     — the append-only audit log (see audit.py)
- ``artifact.json``   — the structured run artifact
- ``artifact.md``     — the human-readable ticket/PR-style artifact
"""

from __future__ import annotations

import uuid
from pathlib import Path

from .models import Plan, RunArtifact

DEFAULT_BASE_DIR = Path("data/runs")


class RunStore:
    def __init__(self, base_dir: Path = DEFAULT_BASE_DIR) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def new_run_id() -> str:
        return f"run-{uuid.uuid4().hex[:12]}"

    def run_dir(self, run_id: str) -> Path:
        d = self.base_dir / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def audit_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "audit.jsonl"

    def plan_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "plan.json"

    def artifact_json_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "artifact.json"

    def artifact_md_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "artifact.md"

    def save_plan(self, run_id: str, plan: Plan) -> None:
        self.plan_path(run_id).write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    def load_plan(self, run_id: str) -> Plan | None:
        path = self.plan_path(run_id)
        if not path.exists():
            return None
        return Plan.model_validate_json(path.read_text(encoding="utf-8"))

    def save_artifact(self, run_id: str, artifact: RunArtifact, markdown: str) -> None:
        self.artifact_json_path(run_id).write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
        self.artifact_md_path(run_id).write_text(markdown, encoding="utf-8")

    def load_artifact(self, run_id: str) -> RunArtifact | None:
        path = self.artifact_json_path(run_id)
        if not path.exists():
            return None
        return RunArtifact.model_validate_json(path.read_text(encoding="utf-8"))

    def load_artifact_markdown(self, run_id: str) -> str | None:
        path = self.artifact_md_path(run_id)
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    def list_runs(self) -> list[str]:
        if not self.base_dir.exists():
            return []
        return sorted(p.name for p in self.base_dir.iterdir() if p.is_dir())

    def run_exists(self, run_id: str) -> bool:
        return (self.base_dir / run_id).is_dir()
