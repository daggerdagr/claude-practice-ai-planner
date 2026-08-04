"""Read-only inspection API over past runs.

Run with: `uvicorn guarded_ops_agent.api:app --reload`

Approval stays CLI-only in this version — this API exposes nothing that can
mutate a run.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException

from .audit import AuditLog
from .storage import RunStore

app = FastAPI(title="Guarded Ops Agent — Run Inspector")
store = RunStore()


@app.get("/runs")
def list_runs() -> list[dict]:
    runs = []
    for run_id in store.list_runs():
        artifact = store.load_artifact(run_id)
        plan = store.load_plan(run_id)
        runs.append(
            {
                "run_id": run_id,
                "status": artifact.status.value if artifact else "in_progress",
                "request": artifact.request if artifact else None,
                "plan_summary": plan.summary if plan else None,
            }
        )
    return runs


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    if not store.run_exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    plan = store.load_plan(run_id)
    artifact = store.load_artifact(run_id)
    return {
        "run_id": run_id,
        "plan": plan.model_dump() if plan else None,
        "artifact": artifact.model_dump() if artifact else None,
    }


@app.get("/runs/{run_id}/audit")
def get_audit(run_id: str) -> list[dict]:
    if not store.run_exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    events = AuditLog.read(store.audit_path(run_id))
    return [event.model_dump() for event in events]


@app.get("/runs/{run_id}/artifact")
def get_artifact(run_id: str) -> dict:
    if not store.run_exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    artifact = store.load_artifact(run_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="artifact not yet available for this run")
    markdown = store.load_artifact_markdown(run_id)
    return {"artifact": artifact.model_dump(), "markdown": markdown}
