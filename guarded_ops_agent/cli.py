"""CLI entrypoint: `python -m guarded_ops_agent.cli run "<request>"`."""

from __future__ import annotations

import argparse
import sys

from .approval import cli_approval
from .orchestrator import Orchestrator
from .planner import PlannerError, generate_plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="guarded-ops-agent", description="Guarded Ops Agent CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Submit a natural-language operational request")
    run_parser.add_argument("request", help="The operational request, e.g. 'restart payments-api'")

    args = parser.parse_args(argv)

    if args.command == "run":
        return _run(args.request)

    parser.print_help()
    return 1


def _run(request: str) -> int:
    print(f"Request: {request}")
    print("Generating plan...")
    try:
        plan = generate_plan(request)
    except PlannerError as exc:
        print(f"Planner error: {exc}", file=sys.stderr)
        return 1

    print()
    print(f"Plan: {plan.summary}")
    for step in plan.steps:
        kind = "WRITE" if step.write else "read"
        print(f"  {step.step_number}. [{kind}] {step.description} -> {step.tool_name}({step.tool_args})")
        if step.capability_gap:
            print(f"       ⚠ caveat: {step.capability_gap}")
    if plan.unaddressed_requests:
        print()
        print("⚠ This plan cannot address the following part(s) of your request:")
        for item in plan.unaddressed_requests:
            print(f"  - {item}")
    print()

    # Reuse the plan we already generated instead of letting the orchestrator
    # call the planner again — the injected `planner` is only invoked once
    # per run, so this doesn't skip anything, it just avoids a second
    # (costly, potentially different) planning call.
    orchestrator = Orchestrator(planner=lambda _request: plan, approval=cli_approval)
    result = orchestrator.run(request)

    print()
    print(f"Run {result.run_id} finished with status: {result.status.value}")
    print(f"Artifact:  data/runs/{result.run_id}/artifact.md")
    print(f"Audit log: data/runs/{result.run_id}/audit.jsonl")

    return 0 if result.status.value == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
