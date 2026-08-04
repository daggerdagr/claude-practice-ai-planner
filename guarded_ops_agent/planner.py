"""Turns a natural-language operational request into a step-by-step Plan.

Uses the Claude API with a JSON-schema structured output so the response is
guaranteed to parse. Tool arguments are generated as a JSON-encoded string
(rather than a free-form nested object) because structured-output schemas
require every object to declare `additionalProperties: false`, which doesn't
fit tool args that vary per tool — the string is parsed and validated against
the tool's own Pydantic model in tools.py.
"""

from __future__ import annotations

import json
import os

import anthropic

from .models import Plan, PlanStep
from .tools import TOOL_SPECS, tool_catalog_prompt

DEFAULT_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-5")

SYSTEM_PROMPT = """You are the planning component of a guarded ops agent. Given an
operator's natural-language request, produce a step-by-step plan built ONLY from the
tools listed below. Prefer read-only tools to gather information before proposing a
state-changing action. Every state-changing tool call must be its own step, and should
only be included when the request actually requires it.

Available tools:
{tool_catalog}
""".strip()

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "A short paragraph explaining what this plan does and why.",
        },
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "step_number": {"type": "integer"},
                    "description": {
                        "type": "string",
                        "description": "Plain-English description of this step.",
                    },
                    "tool_name": {
                        "type": "string",
                        "enum": list(TOOL_SPECS.keys()),
                    },
                    "tool_args_json": {
                        "type": "string",
                        "description": (
                            "JSON-encoded object of arguments for the tool, "
                            'e.g. \'{"server_id": "payments-api"}\'.'
                        ),
                    },
                    "write": {
                        "type": "boolean",
                        "description": "True if this tool call changes state.",
                    },
                },
                "required": ["step_number", "description", "tool_name", "tool_args_json", "write"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "steps"],
    "additionalProperties": False,
}


class PlannerError(Exception):
    pass


def generate_plan(request: str, model: str | None = None) -> Plan:
    client = anthropic.Anthropic()
    system = SYSTEM_PROMPT.format(tool_catalog=tool_catalog_prompt())

    try:
        response = client.messages.create(
            model=model or DEFAULT_MODEL,
            max_tokens=4096,
            system=system,
            output_config={"format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
            messages=[{"role": "user", "content": request}],
        )
    except anthropic.APIConnectionError as exc:
        raise PlannerError(f"could not reach the Claude API: {exc}") from exc
    except anthropic.AuthenticationError as exc:
        raise PlannerError(
            "authentication failed — set ANTHROPIC_API_KEY or run `ant auth login`"
        ) from exc
    except anthropic.APIStatusError as exc:
        raise PlannerError(f"Claude API error ({exc.status_code}): {exc.message}") from exc
    except TypeError as exc:
        # The SDK raises a bare TypeError (not an AnthropicError subclass)
        # when it can't resolve any credential source at all.
        if "authentication method" in str(exc).lower():
            raise PlannerError(
                "no Claude API credentials found — set ANTHROPIC_API_KEY or run `ant auth login`"
            ) from exc
        raise

    if response.stop_reason == "refusal":
        raise PlannerError("the model declined to produce a plan for this request")

    text_block = next((b for b in response.content if b.type == "text"), None)
    if text_block is None:
        raise PlannerError("planner response contained no text content")

    try:
        raw = json.loads(text_block.text)
    except json.JSONDecodeError as exc:
        raise PlannerError(f"planner returned invalid JSON: {exc}") from exc

    steps: list[PlanStep] = []
    for raw_step in raw["steps"]:
        try:
            tool_args = json.loads(raw_step["tool_args_json"])
        except json.JSONDecodeError as exc:
            raise PlannerError(
                f"step {raw_step.get('step_number')} has invalid tool_args_json: {exc}"
            ) from exc

        tool_name = raw_step["tool_name"]
        spec = TOOL_SPECS.get(tool_name)
        if spec is None:
            raise PlannerError(f"planner referenced unknown tool {tool_name!r}")

        steps.append(
            PlanStep(
                step_number=raw_step["step_number"],
                description=raw_step["description"],
                tool_name=tool_name,
                tool_args=tool_args,
                # The write flag is authoritative from our own tool catalog —
                # never trust the model's self-reported write/read claim for
                # something this security-sensitive.
                write=spec.write,
            )
        )

    return Plan(summary=raw["summary"], steps=steps)
