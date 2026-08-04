from __future__ import annotations

import pytest

from guarded_ops_agent import tools
from guarded_ops_agent.tools import ToolError, execute_tool


def test_list_servers_returns_all_known_servers():
    result = execute_tool("list_servers", {})
    assert set(result["servers"]) == set(tools.SERVERS)


def test_get_server_status_known_server():
    result = execute_tool("get_server_status", {"server_id": "payments-api"})
    assert result["server_id"] == "payments-api"
    assert result["status"] == tools.SERVERS["payments-api"]["status"]


def test_get_server_status_unknown_server_raises():
    with pytest.raises(ToolError):
        execute_tool("get_server_status", {"server_id": "does-not-exist"})


def test_restart_service_sets_healthy_and_increments_count():
    before = tools.SERVERS["billing-worker"]["restart_count"]
    result = execute_tool("restart_service", {"server_id": "billing-worker"})
    assert result["status"] == "healthy"
    assert result["restart_count"] == before + 1
    assert tools.SERVERS["billing-worker"]["status"] == "healthy"


def test_scale_deployment_updates_replicas():
    result = execute_tool("scale_deployment", {"server_id": "web-frontend", "replicas": 8})
    assert result["replicas"] == 8
    assert tools.SERVERS["web-frontend"]["replicas"] == 8


def test_scale_deployment_rejects_non_positive_replicas():
    with pytest.raises(ToolError):
        execute_tool("scale_deployment", {"server_id": "web-frontend", "replicas": 0})


def test_execute_tool_unknown_tool_raises():
    with pytest.raises(ToolError):
        execute_tool("delete_everything", {})


def test_execute_tool_missing_required_arg_raises():
    with pytest.raises(ToolError):
        execute_tool("get_server_status", {})
