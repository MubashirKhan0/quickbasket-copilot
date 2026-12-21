from __future__ import annotations

import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii

LEVELS = frozenset({"INFO", "WARNING", "ERROR"})
EVENT_LEVELS: dict[str, str] = {
    "message_in": "INFO",
    "message_out": "INFO",
    "tool_call": "INFO",
    "approval": "INFO",
    "guardrail_blocked": "WARNING",
    "prompt_leak_blocked": "WARNING",
    "chat_flagged": "WARNING",
    "error": "ERROR",
}
TEXT_LIMITS: dict[str, int] = {
    "message_in": 500,
    "message_out": 500,
    "guardrail_blocked": 200,
}
SECRET_KEY_MARKERS = (
    "apikey",
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "credential",
    "privatekey",
)
REDACTED = "[REDACTED]"

_WRITE_LOCK = threading.Lock()


class LogWriteError(RuntimeError):
    """Raised when a log event could not be written safely."""


def _is_secret_key(key: Any) -> bool:
    normalized = "".join(character for character in str(key).lower() if character.isalnum())
    if normalized == "key":
        return True
    return any(marker in normalized for marker in SECRET_KEY_MARKERS)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return mask_pii(value)
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if _is_secret_key(key):
                cleaned[key_text] = REDACTED
            else:
                cleaned[key_text] = _sanitize_value(item)
        return cleaned
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_value(item) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return mask_pii(str(value))


def _resolve_level(event: str, level: str) -> str:
    normalized = str(level or "INFO").strip().upper()
    if normalized == "INFO" and event in EVENT_LEVELS:
        return EVENT_LEVELS[event]
    if normalized not in LEVELS:
        raise ValueError("level must be INFO, WARNING or ERROR.")
    return normalized


def _sanitize_fields(event: str, fields: dict[str, Any]) -> dict[str, Any]:
    limit = TEXT_LIMITS.get(event)
    cleaned: dict[str, Any] = {}
    for key, value in fields.items():
        if key == "thread_id" and (value is None or str(value).strip() == ""):
            continue
        if _is_secret_key(key):
            cleaned[str(key)] = REDACTED
            continue
        safe_value = _sanitize_value(value)
        if key == "text" and limit is not None and isinstance(safe_value, str):
            safe_value = safe_value[:limit]
        cleaned[str(key)] = safe_value
    return cleaned


def _append_line(path: Path, line: str) -> None:
    data = line.encode("utf-8")
    with _WRITE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o644,
        )
        try:
            written = 0
            while written < len(data):
                written += os.write(descriptor, data[written:])
        finally:
            os.close(descriptor)


def log_event(path: str | Path, event: str, level: str = "INFO", **fields: Any) -> dict[str, Any]:
    """Append one safe JSON line to the log file and return the written record."""
    log_path = Path(path)
    event_name = str(event)
    record: dict[str, Any] = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "level": _resolve_level(event_name, level),
        "event": event_name,
    }
    record.update(_sanitize_fields(event_name, fields))
    line = json.dumps(record, ensure_ascii=False) + "\n"

    try:
        _append_line(log_path, line)
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise LogWriteError(
            f"Could not write '{event_name}' log event to {log_path.name}: {reason}"
        ) from None

    return record


def safe_log_event(
    path: str | Path, event: str, level: str = "INFO", **fields: Any
) -> dict[str, Any] | None:
    """Write a log event, warning on stderr instead of crashing the chat."""
    try:
        return log_event(path, event, level=level, **fields)
    except (LogWriteError, ValueError) as exc:
        print(f"Logging warning: {exc}", file=sys.stderr)
        return None
