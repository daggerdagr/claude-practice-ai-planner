"""Mock DevOps tool APIs.

Everything here is in-memory and side-effect-free outside the process — safe
to call repeatedly. Two tools are read-only (`list_servers`,
`get_server_status`); two are state-changing (`restart_service`,
`scale_deployment`) and must go through the orchestrator's approval gate
before they're ever invoked.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError


class ToolError(Exception):
    """Raised for unknown tools, unknown servers, or invalid arguments."""


# In-memory server registry. Mutated in place by the write tools.
SERVERS: dict[str, dict[str, Any]] = {
    "payments-api": {"status": "degraded", "replicas": 3, "region": "us-east-1", "restart_count": 0},
    "web-frontend": {"status": "healthy", "replicas": 5, "region": "us-east-1", "restart_count": 0},
    "auth-service": {"status": "healthy", "replicas": 2, "region": "us-west-2", "restart_count": 0},
    "billing-worker": {"status": "degraded", "replicas": 1, "region": "us-east-1", "restart_count": 0},
}


def _server_snapshot() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(SERVERS)


def _require_server(server_id: str) -> dict[str, Any]:
    server = SERVERS.get(server_id)
    if server is None:
        known = ", ".join(sorted(SERVERS))
        raise ToolError(f"unknown server_id {server_id!r} — known servers: {known}")
    return server


# --- Argument models -------------------------------------------------------


class NoArgs(BaseModel):
    pass


class ServerIdArgs(BaseModel):
    server_id: str = Field(description="The server/service identifier, e.g. 'payments-api'")


class ScaleDeploymentArgs(BaseModel):
    server_id: str = Field(description="The server/service identifier, e.g. 'payments-api'")
    replicas: int = Field(gt=0, description="Target replica count")


# --- Tool implementations ---------------------------------------------------


def list_servers(_: NoArgs) -> dict[str, Any]:
    return {"servers": _server_snapshot()}


def get_server_status(args: ServerIdArgs) -> dict[str, Any]:
    server = _require_server(args.server_id)
    return {"server_id": args.server_id, **copy.deepcopy(server)}


def restart_service(args: ServerIdArgs) -> dict[str, Any]:
    server = _require_server(args.server_id)
    server["status"] = "healthy"
    server["restart_count"] += 1
    return {"server_id": args.server_id, **copy.deepcopy(server)}


def scale_deployment(args: ScaleDeploymentArgs) -> dict[str, Any]:
    server = _require_server(args.server_id)
    server["replicas"] = args.replicas
    return {"server_id": args.server_id, **copy.deepcopy(server)}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    write: bool
    args_model: type[BaseModel]
    func: Callable[[BaseModel], dict[str, Any]]


TOOL_SPECS: dict[str, ToolSpec] = {
    "list_servers": ToolSpec(
        name="list_servers",
        description="List all known servers/services and their current status, replica count, and region.",
        write=False,
        args_model=NoArgs,
        func=list_servers,
    ),
    "get_server_status": ToolSpec(
        name="get_server_status",
        description="Get the current status, replica count, and region for one server/service.",
        write=False,
        args_model=ServerIdArgs,
        func=get_server_status,
    ),
    "restart_service": ToolSpec(
        name="restart_service",
        description="Restart a service. State-changing — sets status to healthy and increments restart_count.",
        write=True,
        args_model=ServerIdArgs,
        func=restart_service,
    ),
    "scale_deployment": ToolSpec(
        name="scale_deployment",
        description="Change the replica count for a service. State-changing.",
        write=True,
        args_model=ScaleDeploymentArgs,
        func=scale_deployment,
    ),
}


def execute_tool(tool_name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
    """Validate raw_args against the tool's schema and run it."""
    spec = TOOL_SPECS.get(tool_name)
    if spec is None:
        known = ", ".join(sorted(TOOL_SPECS))
        raise ToolError(f"unknown tool {tool_name!r} — known tools: {known}")
    try:
        parsed_args = spec.args_model(**raw_args)
    except ValidationError as exc:
        raise ToolError(f"invalid arguments for {tool_name!r}: {exc}") from exc
    return spec.func(parsed_args)


def tool_catalog_prompt() -> str:
    """Render the tool catalog as text for the planner's system prompt."""
    lines: list[str] = []
    for spec in TOOL_SPECS.values():
        kind = "WRITE (requires human approval)" if spec.write else "READ-ONLY"
        schema = spec.args_model.model_json_schema().get("properties", {})
        args_desc = json.dumps(schema, indent=None) if schema else "{} (no arguments)"
        lines.append(f"- {spec.name} [{kind}]: {spec.description}\n  args schema: {args_desc}")
    return "\n".join(lines)
