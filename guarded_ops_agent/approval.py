"""The human-approval gate for state-changing steps.

`cli_approval` is the default implementation the CLI wires into the
Orchestrator: it prints the pending action and blocks on a y/n prompt in the
terminal. The Orchestrator only depends on the callable's signature
(`PlanStep -> ApprovalRecord`), so tests substitute a fake that never touches
stdin.
"""

from __future__ import annotations

import getpass
import json

from .models import ApprovalRecord, PlanStep


def cli_approval(step: PlanStep) -> ApprovalRecord:
    approver = getpass.getuser()

    print()
    print("=" * 60)
    print(f"APPROVAL REQUIRED — step {step.step_number}: {step.tool_name}")
    print(f"  {step.description}")
    print(f"  args: {json.dumps(step.tool_args)}")
    if step.capability_gap:
        print(f"  ⚠ CAVEAT (not checked or enforced by this system): {step.capability_gap}")
    print("=" * 60)

    while True:
        raw = input(f"Approve as '{approver}'? [y/N]: ").strip().lower()
        if raw in ("y", "yes"):
            return ApprovalRecord(step_number=step.step_number, approver=approver, granted=True)
        if raw in ("", "n", "no"):
            reason = input("Reason for denial (optional, press enter to skip): ").strip() or None
            return ApprovalRecord(
                step_number=step.step_number, approver=approver, granted=False, reason=reason
            )
        print("Please answer 'y' or 'n'.")
