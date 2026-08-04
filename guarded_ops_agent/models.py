from __future__ import annotations

import datetime as dt
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

ToolName = Literal[
    "list_servers",
    "get_server_status",
    "restart_service",
    "scale_deployment",
]

EventType = Literal[
    "plan_generated",
    "tool_call",
    "tool_result",
    "tool_error",
    "approval_requested",
    "approval_granted",
    "approval_denied",
    "staleness_check",
    "run_completed",
    "run_aborted",
    "artifact_created",
]


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    ABORTED = "aborted"
    FAILED = "failed"


def utcnow_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


class PlanStep(BaseModel):
    step_number: int
    description: str
    tool_name: ToolName
    tool_args: dict[str, Any] = Field(default_factory=dict)
    write: bool


class Plan(BaseModel):
    summary: str
    steps: list[PlanStep]


class AuditEvent(BaseModel):
    ts: str = Field(default_factory=utcnow_iso)
    run_id: str
    seq: int
    type: EventType
    detail: dict[str, Any] = Field(default_factory=dict)


class ApprovalRecord(BaseModel):
    step_number: int
    approver: str
    granted: bool
    reason: str | None = None
    ts: str = Field(default_factory=utcnow_iso)


class StepOutcome(BaseModel):
    step_number: int
    description: str
    tool_name: ToolName
    tool_args: dict[str, Any]
    write: bool
    executed: bool
    result: Any | None = None
    error: str | None = None


class RunArtifact(BaseModel):
    run_id: str
    request: str
    created_at: str
    status: RunStatus
    plan_summary: str
    steps: list[StepOutcome]
    approvals: list[ApprovalRecord]
