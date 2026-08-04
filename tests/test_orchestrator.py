from __future__ import annotations

from guarded_ops_agent import tools
from guarded_ops_agent.audit import AuditLog
from guarded_ops_agent.models import ApprovalRecord, Plan, PlanStep, RunStatus
from guarded_ops_agent.orchestrator import Orchestrator


def _restart_plan() -> Plan:
    return Plan(
        summary="Check payments-api then restart it.",
        steps=[
            PlanStep(
                step_number=1,
                description="Check current status of payments-api",
                tool_name="get_server_status",
                tool_args={"server_id": "payments-api"},
                write=False,
            ),
            PlanStep(
                step_number=2,
                description="Restart payments-api",
                tool_name="restart_service",
                tool_args={"server_id": "payments-api"},
                write=True,
            ),
        ],
    )


def _fixed_planner(plan: Plan):
    return lambda _request: plan


def _fixed_approval(granted: bool, approver: str = "tester"):
    def _approve(step) -> ApprovalRecord:
        return ApprovalRecord(step_number=step.step_number, approver=approver, granted=granted)

    return _approve


def test_full_run_with_approval_executes_write_step_and_completes(run_store):
    orchestrator = Orchestrator(
        planner=_fixed_planner(_restart_plan()),
        approval=_fixed_approval(True),
        store=run_store,
    )

    result = orchestrator.run("restart payments-api")

    assert result.status == RunStatus.COMPLETED
    assert tools.SERVERS["payments-api"]["status"] == "healthy"
    assert len(result.approvals) == 1
    assert result.approvals[0].granted is True
    assert all(step.executed for step in result.steps)

    events = AuditLog.read(run_store.audit_path(result.run_id))
    event_types = [e.type for e in events]
    assert "plan_generated" in event_types
    assert "approval_requested" in event_types
    assert "approval_granted" in event_types
    assert "run_completed" in event_types
    assert "artifact_created" in event_types

    artifact = run_store.load_artifact(result.run_id)
    assert artifact is not None
    assert artifact.status == RunStatus.COMPLETED
    assert run_store.load_artifact_markdown(result.run_id)


def test_denied_approval_aborts_before_write_step_runs(run_store):
    orchestrator = Orchestrator(
        planner=_fixed_planner(_restart_plan()),
        approval=_fixed_approval(False),
        store=run_store,
    )

    original_status = tools.SERVERS["payments-api"]["status"]
    result = orchestrator.run("restart payments-api")

    assert result.status == RunStatus.ABORTED
    # The write step must never have executed.
    assert tools.SERVERS["payments-api"]["status"] == original_status
    write_outcome = next(s for s in result.steps if s.write)
    assert write_outcome.executed is False
    assert write_outcome.error == "not approved"

    events = AuditLog.read(run_store.audit_path(result.run_id))
    event_types = [e.type for e in events]
    assert "approval_denied" in event_types
    assert "run_aborted" in event_types
    # A denied write must never generate a tool_call for that step.
    tool_call_steps = [e.detail["step_number"] for e in events if e.type == "tool_call"]
    assert 2 not in tool_call_steps

    artifact = run_store.load_artifact(result.run_id)
    assert artifact.status == RunStatus.ABORTED
    assert artifact.approvals[0].granted is False


def test_stale_precondition_aborts_before_write_executes(run_store):
    def approval_that_causes_drift(step) -> ApprovalRecord:
        # Simulate someone else changing payments-api's state while this
        # approval was pending — a race the original plan had no visibility
        # into. The write must not be trusted to still be safe just because
        # a human clicked "approve" based on stale information.
        tools.SERVERS["payments-api"]["replicas"] = 99
        return ApprovalRecord(step_number=step.step_number, approver="tester", granted=True)

    orchestrator = Orchestrator(
        planner=_fixed_planner(_restart_plan()),
        approval=approval_that_causes_drift,
        store=run_store,
    )

    result = orchestrator.run("restart payments-api")

    assert result.status == RunStatus.ABORTED
    # The write must never execute despite being approved.
    assert tools.SERVERS["payments-api"]["status"] != "healthy"
    write_outcome = next(s for s in result.steps if s.write)
    assert write_outcome.executed is False
    assert "state changed" in write_outcome.error

    events = AuditLog.read(run_store.audit_path(result.run_id))
    staleness_events = [e for e in events if e.type == "staleness_check"]
    assert len(staleness_events) == 1
    assert staleness_events[0].detail["stale"] is True

    artifact = run_store.load_artifact(result.run_id)
    assert artifact.status == RunStatus.ABORTED


def test_write_step_without_a_prior_read_skips_staleness_check(run_store):
    plan = Plan(
        summary="Restart payments-api directly, with no prior read step.",
        steps=[
            PlanStep(
                step_number=1,
                description="Restart payments-api",
                tool_name="restart_service",
                tool_args={"server_id": "payments-api"},
                write=True,
            )
        ],
    )
    orchestrator = Orchestrator(
        planner=_fixed_planner(plan),
        approval=_fixed_approval(True),
        store=run_store,
    )

    result = orchestrator.run("restart payments-api")

    assert result.status == RunStatus.COMPLETED
    assert tools.SERVERS["payments-api"]["status"] == "healthy"
    events = AuditLog.read(run_store.audit_path(result.run_id))
    assert not any(e.type == "staleness_check" for e in events)


def test_capability_gap_flows_through_audit_and_artifact(run_store):
    plan = Plan(
        summary="Restart payments-api only if it's degraded.",
        unaddressed_requests=["Notify the on-call team — no tool can send notifications."],
        steps=[
            PlanStep(
                step_number=1,
                description="Check current status of payments-api",
                tool_name="get_server_status",
                tool_args={"server_id": "payments-api"},
                write=False,
            ),
            PlanStep(
                step_number=2,
                description="Restart payments-api",
                tool_name="restart_service",
                tool_args={"server_id": "payments-api"},
                write=True,
                capability_gap=(
                    "The operator asked to restart only if degraded; this call restarts "
                    "unconditionally once approved."
                ),
            ),
        ],
    )
    orchestrator = Orchestrator(
        planner=_fixed_planner(plan),
        approval=_fixed_approval(True),
        store=run_store,
    )

    result = orchestrator.run("restart payments-api if degraded, and notify on-call")

    assert result.status == RunStatus.COMPLETED

    # Plan-level gap: recorded at plan-generation time, not just derivable
    # from the final artifact — a retroactive audit sees it even if the run
    # is inspected mid-flight from the audit log alone.
    events = AuditLog.read(run_store.audit_path(result.run_id))
    plan_generated = next(e for e in events if e.type == "plan_generated")
    assert plan.unaddressed_requests[0] in plan_generated.detail["unaddressed_requests"]

    # Step-level gap: recorded on the approval_requested event, before the
    # approver even responds.
    approval_requested = next(e for e in events if e.type == "approval_requested")
    assert approval_requested.detail["capability_gap"] == plan.steps[1].capability_gap

    # Both persist into the artifact, not just the live audit stream.
    artifact = run_store.load_artifact(result.run_id)
    assert artifact.unaddressed_requests == plan.unaddressed_requests
    write_step_outcome = next(s for s in artifact.steps if s.write)
    assert write_step_outcome.capability_gap == plan.steps[1].capability_gap


def test_tool_error_on_read_step_marks_run_failed(run_store):
    plan = Plan(
        summary="Check a server that doesn't exist.",
        steps=[
            PlanStep(
                step_number=1,
                description="Check status of a bogus server",
                tool_name="get_server_status",
                tool_args={"server_id": "nonexistent-server"},
                write=False,
            )
        ],
    )
    orchestrator = Orchestrator(
        planner=_fixed_planner(plan),
        approval=_fixed_approval(True),
        store=run_store,
    )

    result = orchestrator.run("check bogus server")

    assert result.status == RunStatus.FAILED
    assert result.steps[0].executed is False
    assert result.steps[0].error is not None

    events = AuditLog.read(run_store.audit_path(result.run_id))
    assert any(e.type == "tool_error" for e in events)
