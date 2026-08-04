from __future__ import annotations

from guarded_ops_agent.audit import AuditLog


def test_append_writes_one_json_line_per_event(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path, run_id="run-1")

    log.append("plan_generated", {"summary": "do the thing"})
    log.append("tool_call", {"tool_name": "list_servers"})

    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2


def test_events_are_read_back_in_order_with_incrementing_seq(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path, run_id="run-1")

    log.append("plan_generated", {})
    log.append("tool_call", {"tool_name": "list_servers"})
    log.append("tool_result", {"result": {"ok": True}})

    events = AuditLog.read(path)
    assert [e.type for e in events] == ["plan_generated", "tool_call", "tool_result"]
    assert [e.seq for e in events] == [1, 2, 3]
    assert all(e.run_id == "run-1" for e in events)


def test_reopening_the_same_log_continues_the_sequence(tmp_path):
    path = tmp_path / "audit.jsonl"
    first = AuditLog(path, run_id="run-1")
    first.append("plan_generated", {})
    first.append("tool_call", {})

    second = AuditLog(path, run_id="run-1")
    second.append("tool_result", {})

    events = AuditLog.read(path)
    assert [e.seq for e in events] == [1, 2, 3]


def test_read_missing_file_returns_empty_list(tmp_path):
    assert AuditLog.read(tmp_path / "does-not-exist.jsonl") == []
