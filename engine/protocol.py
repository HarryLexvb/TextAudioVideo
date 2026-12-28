from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

PROTOCOL_VERSION = 1
ADDITIONAL_COMMANDS = {"finish_queue"}
MESSAGE_TYPES = {"hello", "ready", "create_job", "create_manual_job", "start_job", "start_queue", "cancel_job", "retry_job", "get_settings", "get_state_snapshot", "set_settings", "shutdown", "job_added", "job_started", "progress", "job_completed", "job_failed", "job_cancelling", "job_cancelled", "state_snapshot", "settings_updated", "backend_error", "backend_status", "ack"}


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Envelope:
    message_type: str
    request_id: str | None = None
    job_id: str | None = None
    payload: dict[str, Any] | None = None
    protocol_version: int = PROTOCOL_VERSION
    timestamp: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"protocol_version": self.protocol_version, "message_type": self.message_type, "request_id": self.request_id, "job_id": self.job_id, "timestamp": self.timestamp or datetime.now(timezone.utc).isoformat(), "payload": self.payload or {}}

    @classmethod
    def from_dict(cls, raw: object) -> "Envelope":
        if not isinstance(raw, dict):
            raise ProtocolError("message must be an object")
        version, message_type, payload = raw.get("protocol_version"), raw.get("message_type"), raw.get("payload", {})
        if type(version) is not int or version != PROTOCOL_VERSION:
            raise ProtocolError(f"unsupported protocol_version: {version!r}")
        if not isinstance(message_type, str) or message_type not in MESSAGE_TYPES | ADDITIONAL_COMMANDS:
            raise ProtocolError(f"unknown message_type: {message_type!r}")
        if not isinstance(payload, dict):
            raise ProtocolError("payload must be an object")
        for key in ("request_id", "job_id", "timestamp"):
            value = raw.get(key)
            if value is not None and (not isinstance(value, str) or len(value) > 128):
                raise ProtocolError(f"invalid {key}")
        return cls(message_type, raw.get("request_id"), raw.get("job_id"), payload, version, raw.get("timestamp"))
