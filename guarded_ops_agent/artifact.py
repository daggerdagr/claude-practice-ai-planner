"""Build the ticket/PR-style artifact that closes out a run."""

from __future__ import annotations

import json

from .models import ApprovalRecord, Plan, RunArtifact, RunStatus, StepOutcome, utcnow_iso


def build_artifact(
    run_id: str,
    request: str,
    plan: Plan,
    steps: list[StepOutcome],
    approvals: list[ApprovalRecord],
    status: RunStatus,
) -> RunArtifact:
    return RunArtifact(
        run_id=run_id,
        request=request,
        created_at=utcnow_iso(),
        status=status,
        plan_summary=plan.summary,
        steps=steps,
        approvals=approvals,
        unaddressed_requests=plan.unaddressed_requests,
    )


def render_markdown(artifact: RunArtifact) -> str:
    lines: list[str] = []
    lines.append(f"# Ops Run `{artifact.run_id}`")
    lines.append("")
    lines.append(f"**Status:** {artifact.status.value}")
    lines.append(f"**Requested:** {artifact.request}")
    lines.append(f"**Created:** {artifact.created_at}")
    lines.append("")
    lines.append("## Plan")
    lines.append("")
    lines.append(artifact.plan_summary)
    lines.append("")
    lines.append("## Unaddressed Requests")
    lines.append("")
    if artifact.unaddressed_requests:
        lines.append(
            "_Parts of the original request that no step in this plan could act on "
            "(no available tool covers them) — these were never attempted:_"
        )
        lines.append("")
        for item in artifact.unaddressed_requests:
            lines.append(f"- ⚠ {item}")
    else:
        lines.append("_None — every part of the request is addressed by this plan._")
    lines.append("")
    lines.append("## Steps")
    lines.append("")
    lines.append("| # | Tool | Write | Executed | Args | Result / Error | Capability Gap |")
    lines.append("|---|------|-------|----------|------|-----------------|----------------|")
    for step in artifact.steps:
        payload = step.error if step.error else json.dumps(step.result)
        gap = step.capability_gap or "—"
        lines.append(
            f"| {step.step_number} | `{step.tool_name}` | "
            f"{'yes' if step.write else 'no'} | {'yes' if step.executed else 'no'} | "
            f"`{json.dumps(step.tool_args)}` | `{payload}` | {gap} |"
        )
    lines.append("")
    lines.append("## Approvals")
    lines.append("")
    if artifact.approvals:
        lines.append("| Step | Approver | Decision | Reason | Timestamp |")
        lines.append("|------|----------|----------|--------|-----------|")
        for approval in artifact.approvals:
            decision = "APPROVED" if approval.granted else "DENIED"
            reason = approval.reason or ""
            lines.append(
                f"| {approval.step_number} | {approval.approver} | {decision} | {reason} | {approval.ts} |"
            )
    else:
        lines.append("_No write actions required approval for this run._")
    lines.append("")
    lines.append(f"_Full audit trail: `data/runs/{artifact.run_id}/audit.jsonl`_")
    lines.append("")
    return "\n".join(lines)
