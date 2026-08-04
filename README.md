# Guarded Ops Agent

A demo "human-in-the-loop" operations agent. A user submits a natural-language
operational request; the system:

1. Produces a step-by-step plan (via the Claude API, structured output).
2. Executes read-only steps automatically against mock tool APIs.
3. **Pauses for explicit human approval** before any state-changing action.
4. On approval, executes the write and emits an auditable artifact
   (ticket/PR-style record) plus an append-only audit log of every step,
   tool call, input, and approver.

Denials are handled the same way: the run stops before the write executes,
and the artifact/audit log record exactly what was (and wasn't) done and why.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Authenticate with Anthropic, either:

- `cp .env.example .env` and set `ANTHROPIC_API_KEY`, or
- run `ant auth login` (the SDK picks up the stored credential automatically —
  no env var needed).

`ANTHROPIC_MODEL` in `.env` overrides the planning model (defaults to
`claude-opus-5`) — useful for pointing at a cheaper model while iterating
locally.

## Running it

```bash
python -m guarded_ops_agent.cli run "Check payments-api status and restart it if it's degraded"
```

This will:

1. Call Claude to turn the request into a plan against the fixed tool
   catalog (`list_servers`, `get_server_status` — read-only;
   `restart_service`, `scale_deployment` — state-changing).
2. Print the plan, then execute every read-only step automatically.
3. Before any state-changing step, print the pending action and prompt
   `Approve as '<you>'? [y/N]:` in the terminal.
4. On approval, execute the step. On denial, abort the run — nothing further
   executes.
5. Write everything to `data/runs/<run_id>/`:
   - `plan.json` — the generated plan
   - `audit.jsonl` — append-only log of every event (plan generation, each
     tool call/result, each approval request/decision, run completion)
   - `artifact.json` / `artifact.md` — the final ticket-style record

## Inspecting past runs (read-only API)

```bash
uvicorn guarded_ops_agent.api:app --reload
```

- `GET /runs` — list all runs with status and request text
- `GET /runs/{run_id}` — plan + artifact for one run
- `GET /runs/{run_id}/audit` — the raw audit log
- `GET /runs/{run_id}/artifact` — the artifact record (JSON + Markdown)

This API is intentionally read-only — approval only ever happens through the
CLI prompt.

## Tests

```bash
pytest
```

All tests run offline against a fake planner and a scripted approval
callback — no `ANTHROPIC_API_KEY` required. They cover: the mock tools
(`tests/test_tools.py`), the append-only audit log
(`tests/test_audit.py`), the full orchestrator state machine — approve,
deny, tool-error, and staleness paths (`tests/test_orchestrator.py`), and
artifact rendering (`tests/test_artifact.py`).

## Design notes

- **The plan is honest about what it can't actually do, and that gets
  persisted, not just displayed.** Step descriptions must describe only the
  literal, unconditional action a tool call performs — no "if X" language —
  because the orchestrator executes every approved step exactly as written,
  with no conditional logic of its own. If the operator's request implied a
  condition or nuance a step doesn't actually check (`PlanStep.capability_gap`),
  or part of the request has no tool that can do it at all
  (`Plan.unaddressed_requests`), the planner is required to say so explicitly
  in those structured fields instead of writing it into prose the system
  can't act on. Both flow through to every layer that matters for an audit:
  the live approval prompt (`approval.py`, `cli.py`), the audit log
  (`approval_requested` and `plan_generated` events), and the final artifact
  — so a caveat is never something you'd only have caught by watching the
  terminal at the moment it happened.
- **Approved writes are re-verified against fresh state right before they
  execute, not just at plan time.** An approval can sit pending for an
  arbitrary amount of time; if the target server's state drifted from what
  the plan's read step captured (someone else restarted it, replica count
  changed, etc.), the orchestrator aborts instead of executing a write based
  on a stale premise. See `Orchestrator._check_staleness` in
  `orchestrator.py`.
- **The write/read flag is never trusted from the model.** The planner asks
  Claude for a plan, but whether a step is state-changing is always looked
  up from the tool catalog in `tools.py`, not from what the model claims —
  a compromised or mistaken plan can't talk its way past the approval gate.
- **Tool arguments are a JSON-encoded string in the planner's structured
  output**, then parsed and validated against each tool's own Pydantic
  model. This works around the JSON Schema structured-outputs requirement
  that every object declare `additionalProperties: false`, which doesn't fit
  arguments that vary per tool.
- **The audit log is append-only** (`audit.py`) — every event is a new line
  in a JSONL file; nothing is ever rewritten.
- **The orchestrator takes the planner and approval callback as injected
  dependencies**, so the full approve/deny/error state machine is testable
  without a network call or a terminal.

## Known Issues / Future Work

**Safety & trust**

- `capability_gap` and `unaddressed_requests` are self-reported by the
  planning model, not independently verified. Unlike the `write` flag
  (checked against the tool catalog in `tools.py`), nothing catches a plan
  that fails to flag a real gap, or invents one that isn't real.
- Approvals have no timeout — a pending write can sit at the `y/n` prompt
  indefinitely. The staleness check catches drift on the target *server*,
  but there's no "this approval expired, re-plan" path for the approval
  itself sitting stale.
- The staleness check only covers write tools with a `server_id` argument,
  and only when the plan included a prior read of that server. A plan that
  goes straight to a write with no read step first gets no staleness
  protection, by design of the current check.

**Operational**

- `tools.SERVERS` is in-memory and process-local — every
  `python -m guarded_ops_agent.cli run` invocation starts from the same
  seed data. State doesn't persist across CLI runs, so you can't chain
  demos ("restart it" then "check it's still healthy" in two separate
  commands) and see the effect of the first.
- The CLI approval prompt is synchronous (`input()`) — there's no way to
  route an approval through anything but the same terminal the request was
  submitted from (no Slack, no second reviewer, no CI-friendly path).
- The FastAPI inspector (`api.py`) has no authentication — fine for local
  use, not for any shared deployment.

**Coverage**

- `approval.py` (the actual terminal I/O) and `api.py` (the FastAPI routes)
  have no automated tests. The state machine they call is thoroughly tested
  via fakes in `test_orchestrator.py`, but the I/O layers themselves aren't.
