"""The core guarded-execution state machine.

Plan -> execute read-only steps automatically -> pause for human approval
before any write step -> execute on approval (or abort on denial) -> emit
audit log + artifact. The planner and approval gate are injected so this can
be driven by the CLI (real Claude call + terminal prompt) or by tests (fake
plan + scripted approval decisions) without touching either.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import tools
from .artifact import build_artifact, render_markdown
from .audit import AuditLog
from .models import ApprovalRecord, Plan, PlanStep, RunArtifact, RunStatus, StepOutcome
from .storage import RunStore
from .tools import ToolError

PlannerFn = Callable[[str], Plan]
ApprovalFn = Callable[[PlanStep], ApprovalRecord]


@dataclass
class RunResult:
    run_id: str
    status: RunStatus
    plan: Plan
    steps: list[StepOutcome]
    approvals: list[ApprovalRecord]
    artifact: RunArtifact
    artifact_markdown: str


class Orchestrator:
    def __init__(self, planner: PlannerFn, approval: ApprovalFn, store: RunStore | None = None) -> None:
        self.planner = planner
        self.approval = approval
        self.store = store or RunStore()

    def run(self, request: str) -> RunResult:
        run_id = self.store.new_run_id()
        audit = AuditLog(self.store.audit_path(run_id), run_id)

        plan = self.planner(request)
        self.store.save_plan(run_id, plan)
        audit.append(
            "plan_generated",
            {"request": request, "summary": plan.summary, "step_count": len(plan.steps)},
        )

        step_outcomes: list[StepOutcome] = []
        approvals: list[ApprovalRecord] = []
        status = RunStatus.RUNNING

        for step in plan.steps:
            if step.write:
                audit.append(
                    "approval_requested",
                    {"step_number": step.step_number, "tool_name": step.tool_name, "tool_args": step.tool_args},
                )
                approval = self.approval(step)
                approvals.append(approval)
                audit.append(
                    "approval_granted" if approval.granted else "approval_denied",
                    {"step_number": step.step_number, "approver": approval.approver, "reason": approval.reason},
                )
                if not approval.granted:
                    step_outcomes.append(
                        StepOutcome(
                            step_number=step.step_number,
                            description=step.description,
                            tool_name=step.tool_name,
                            tool_args=step.tool_args,
                            write=step.write,
                            executed=False,
                            error="not approved",
                        )
                    )
                    status = RunStatus.ABORTED
                    break

            audit.append(
                "tool_call",
                {"step_number": step.step_number, "tool_name": step.tool_name, "tool_args": step.tool_args},
            )
            try:
                result = tools.execute_tool(step.tool_name, step.tool_args)
            except ToolError as exc:
                audit.append("tool_error", {"step_number": step.step_number, "error": str(exc)})
                step_outcomes.append(
                    StepOutcome(
                        step_number=step.step_number,
                        description=step.description,
                        tool_name=step.tool_name,
                        tool_args=step.tool_args,
                        write=step.write,
                        executed=False,
                        error=str(exc),
                    )
                )
                status = RunStatus.FAILED
                break

            audit.append("tool_result", {"step_number": step.step_number, "result": result})
            step_outcomes.append(
                StepOutcome(
                    step_number=step.step_number,
                    description=step.description,
                    tool_name=step.tool_name,
                    tool_args=step.tool_args,
                    write=step.write,
                    executed=True,
                    result=result,
                )
            )
        else:
            # Loop completed without a break — every step ran successfully.
            status = RunStatus.COMPLETED

        audit.append(
            "run_completed" if status == RunStatus.COMPLETED else "run_aborted",
            {"status": status.value},
        )

        artifact = build_artifact(run_id, request, plan, step_outcomes, approvals, status)
        markdown = render_markdown(artifact)
        self.store.save_artifact(run_id, artifact, markdown)
        audit.append("artifact_created", {"artifact_path": str(self.store.artifact_json_path(run_id))})

        return RunResult(
            run_id=run_id,
            status=status,
            plan=plan,
            steps=step_outcomes,
            approvals=approvals,
            artifact=artifact,
            artifact_markdown=markdown,
        )
