from __future__ import annotations

from guarded_ops_agent.artifact import build_artifact, render_markdown
from guarded_ops_agent.models import Plan, PlanStep, RunStatus, StepOutcome


def _plan_with_gaps() -> Plan:
    return Plan(
        summary="Restart payments-api only if it's degraded.",
        unaddressed_requests=["Notify the on-call team — no tool can send notifications."],
        steps=[
            PlanStep(
                step_number=1,
                description="Restart payments-api",
                tool_name="restart_service",
                tool_args={"server_id": "payments-api"},
                write=True,
                capability_gap="Restarts unconditionally; the operator asked for it only if degraded.",
            )
        ],
    )


def test_markdown_surfaces_capability_gap_and_unaddressed_requests_when_present():
    plan = _plan_with_gaps()
    steps = [
        StepOutcome(
            step_number=1,
            description=plan.steps[0].description,
            tool_name=plan.steps[0].tool_name,
            tool_args=plan.steps[0].tool_args,
            write=True,
            executed=True,
            result={"status": "healthy"},
            capability_gap=plan.steps[0].capability_gap,
        )
    ]
    artifact = build_artifact("run-1", "restart payments-api if degraded, notify on-call", plan, steps, [], RunStatus.COMPLETED)
    markdown = render_markdown(artifact)

    assert "## Unaddressed Requests" in markdown
    assert "Notify the on-call team" in markdown
    assert "Capability Gap" in markdown  # column header
    assert "Restarts unconditionally" in markdown


def test_markdown_shows_no_gaps_cleanly_when_none_exist():
    plan = Plan(
        summary="List all servers.",
        steps=[
            PlanStep(
                step_number=1,
                description="List all servers",
                tool_name="list_servers",
                tool_args={},
                write=False,
            )
        ],
    )
    steps = [
        StepOutcome(
            step_number=1,
            description=plan.steps[0].description,
            tool_name=plan.steps[0].tool_name,
            tool_args=plan.steps[0].tool_args,
            write=False,
            executed=True,
            result={"servers": {}},
        )
    ]
    artifact = build_artifact("run-2", "list all servers", plan, steps, [], RunStatus.COMPLETED)
    markdown = render_markdown(artifact)

    assert "_None — every part of the request is addressed by this plan._" in markdown
    # The step row renders an em-dash placeholder in the Capability Gap
    # column for a step that has none.
    step_row = next(line for line in markdown.splitlines() if line.startswith("| 1 | `list_servers`"))
    assert step_row.rstrip().endswith("| — |")
