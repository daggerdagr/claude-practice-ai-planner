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
    # Any way this step's actual tool call falls short of what the operator
    # asked for regarding this specific action — a condition it doesn't
    # check (e.g. "restart it if degraded" when restart_service always
    # restarts unconditionally once approved), a nuance it doesn't honor
    # (e.g. "restart it gently"), or anything else implied but not
    # mechanically true. None if this step's execution fully matches what
    # was asked of it. See planner.py's system prompt for how this is
    # populated, and orchestrator.py/approval.py/artifact.py for how it's
    # surfaced.
    capability_gap: str | None = None


class Plan(BaseModel):
    summary: str
    steps: list[PlanStep]
    # Parts of the operator's request that no step in this plan addresses
    # at all — typically because no available tool can perform the
    # requested action (e.g. "and notify the on-call team" when nothing in
    # the tool catalog can send a notification). Empty if the plan's steps
    # together cover everything that was asked.
    unaddressed_requests: list[str] = Field(default_factory=list)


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
    capability_gap: str | None = None


class RunArtifact(BaseModel):
    run_id: str
    request: str
    created_at: str
    status: RunStatus
    plan_summary: str
    steps: list[StepOutcome]
    approvals: list[ApprovalRecord]
    unaddressed_requests: list[str] = Field(default_factory=list)
