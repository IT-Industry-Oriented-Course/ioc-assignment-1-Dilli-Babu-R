from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from utils.phi_redaction import redact_phi


UTC = timezone.utc


@dataclass(frozen=True)
class AuditEvent:
    timestamp: str
    trace_id: str
    step_id: str
    actor_role: str
    user_request: str
    event_type: str
    tool_name: str | None
    arguments: dict[str, Any] | None
    result: dict[str, Any] | None
    decision: dict[str, Any] | None


class AuditLogger:
    def __init__(self, path: str):
        self._path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def new_trace_id(self) -> str:
        return f"TRACE-{uuid4().hex[:12].upper()}"

    def log(
        self,
        *,
        trace_id: str,
        actor_role: str,
        user_request: str,
        event_type: str,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        decision: dict[str, Any] | None = None,
    ) -> str:
        step_id = f"STEP-{uuid4().hex[:10].upper()}"
        evt = AuditEvent(
            timestamp=datetime.now(tz=UTC).isoformat(),
            trace_id=trace_id,
            step_id=step_id,
            actor_role=actor_role,
            user_request=user_request,
            event_type=event_type,
            tool_name=tool_name,
            arguments=redact_phi(arguments) if arguments is not None else None,
            result=redact_phi(result) if result is not None else None,
            decision=decision,
        )
        with open(self._path, "a", encoding="utf-8") as f:
            f.write(json.dumps(evt.__dict__, ensure_ascii=False) + "\n")
        return step_id
