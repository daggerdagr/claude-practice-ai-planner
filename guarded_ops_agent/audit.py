"""Append-only audit log.

Every plan-generation step, tool call, tool result, and approval decision is
written as one JSON object per line. The log is never rewritten — only
appended to — so it stands on its own as a record of exactly what happened,
in order, regardless of how the run ultimately turns out.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import AuditEvent, EventType


class AuditLog:
    def __init__(self, path: Path, run_id: str) -> None:
        self.path = path
        self.run_id = run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = len(self.read(self.path)) if self.path.exists() else 0

    def append(self, event_type: EventType, detail: dict[str, Any] | None = None) -> AuditEvent:
        self._seq += 1
        event = AuditEvent(run_id=self.run_id, seq=self._seq, type=event_type, detail=detail or {})
        with self.path.open("a", encoding="utf-8") as f:
            f.write(event.model_dump_json())
            f.write("\n")
        return event

    @staticmethod
    def read(path: Path) -> list[AuditEvent]:
        if not path.exists():
            return []
        events: list[AuditEvent] = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                events.append(AuditEvent.model_validate_json(line))
        return events
