"""The core guarded-execution state machine.

Plan -> execute read-only steps automatically -> pause for human approval
before any write step -> re-verify the target hasn't drifted since it was
last read -> execute on approval (or abort on denial/staleness) -> emit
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


def _latest_read_snapshot(step_outcomes: list[StepOutcome], server_id: str) -> dict | None:
    """The most recent successful get_server_status result for server_id
    seen so far in this run, or None if this run never read it."""
    for outcome in reversed(step_outcomes):
        if (
            outcome.executed
            and outcome.tool_name == "get_server_status"
            and outcome.tool_args.get("server_id") == server_id
        ):
            return outcome.result
    return None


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

    def _check_staleness(
        self, step: PlanStep, step_outcomes: list[StepOutcome], audit: AuditLog
    ) -> tuple[str, RunStatus] | None:
        """Re-read the write step's target server right before executing it
        and compare against the last read of that server earlier in this
        run. An approval can sit pending for an arbitrary amount of time —
        this catches the target having drifted out from under the plan's
        premise while a human was deciding. Returns (error_message, status)
        if the write should be aborted instead of executed, else None.
        """
        server_id = step.tool_args.get("server_id")
        if server_id is None:
            return None  # this write tool doesn't target a single server

        baseline = _latest_read_snapshot(step_outcomes, server_id)
        if baseline is None:
            return None  # nothing was read about this server earlier in the run — no premise to check

        try:
            fresh = tools.execute_tool("get_server_status", {"server_id": server_id})
        except ToolError as exc:
            audit.append(
                "staleness_check",
                {"step_number": step.step_number, "server_id": server_id, "error": str(exc)},
            )
            return f"staleness re-check failed: {exc}", RunStatus.FAILED

        stale = fresh != baseline
        audit.append(
            "staleness_check",
            {
                "step_number": step.step_number,
                "server_id": server_id,
                "baseline": baseline,
                "current": fresh,
                "stale": stale,
            },
        )
        if stale:
            return (
                f"aborted: {server_id} state changed since it was last read "
                f"(expected {baseline}, found {fresh}) — re-plan and re-approve",
                RunStatus.ABORTED,
            )
        return None

    def run(self, request: str) -> RunResult:
        run_id = self.store.new_run_id()
        audit = AuditLog(self.store.audit_path(run_id), run_id)

        plan = self.planner(request)
        self.store.save_plan(run_id, plan)
        audit.append(
            "plan_generated",
            {
                "request": request,
                "summary": plan.summary,
                "step_count": len(plan.steps),
                "unaddressed_requests": plan.unaddressed_requests,
            },
        )

        step_outcomes: list[StepOutcome] = []
        approvals: list[ApprovalRecord] = []
        status = RunStatus.RUNNING

        for step in plan.steps:
            if step.write:
                audit.append(
                    "approval_requested",
                    {
                        "step_number": step.step_number,
                        "tool_name": step.tool_name,
                        "tool_args": step.tool_args,
                        "capability_gap": step.capability_gap,
                    },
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
                            capability_gap=step.capability_gap,
                        )
                    )
                    status = RunStatus.ABORTED
                    break

                staleness = self._check_staleness(step, step_outcomes, audit)
                if staleness is not None:
                    message, failure_status = staleness
                    step_outcomes.append(
                        StepOutcome(
                            step_number=step.step_number,
                            description=step.description,
                            tool_name=step.tool_name,
                            tool_args=step.tool_args,
                            write=step.write,
                            executed=False,
                            error=message,
                            capability_gap=step.capability_gap,
                        )
                    )
                    status = failure_status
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
                        capability_gap=step.capability_gap,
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
                    capability_gap=step.capability_gap,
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
