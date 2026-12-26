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
    "login": "INFO",
    "escalated": "INFO",
    "ticket_created": "INFO",
    "ticket_updated": "INFO",
    "refund_paid": "INFO",
    "refund_ticket": "INFO",
    "rate_limited": "WARNING",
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


SUMMARY_KEYS = (
    "messages_in",
    "messages_out",
    "tool_calls",
    "tool_errors",
    "blocked",
    "refunds_approved",
    "refunds_rejected",
    "errors",
)
SUMMARY_LABELS: dict[str, str] = {
    "messages_in": "Messages in",
    "messages_out": "Messages out",
    "tool_calls": "Tool calls",
    "tool_errors": "Tool errors",
    "blocked": "Blocked",
    "refunds_approved": "Refunds approved",
    "refunds_rejected": "Refunds rejected",
    "errors": "Errors",
}


def _is_valid_event(record: Any) -> bool:
    return (
        isinstance(record, dict)
        and isinstance(record.get("event"), str)
        and bool(record["event"].strip())
    )


def read_log_events(path: str | Path) -> list[dict[str, Any]]:
    """Read valid parsed event records, skipping blank and malformed lines."""
    log_path = Path(path)
    if not log_path.is_file():
        return []

    try:
        raw_text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    events: list[dict[str, Any]] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            continue
        if _is_valid_event(record):
            events.append(record)
    return events


def summarize_logs(path: str | Path) -> dict[str, int]:
    """Count log events using only valid parsed lines."""
    summary = {key: 0 for key in SUMMARY_KEYS}

    for record in read_log_events(path):
        event = record.get("event")
        if event == "message_in":
            summary["messages_in"] += 1
        elif event == "message_out":
            summary["messages_out"] += 1
        elif event == "tool_call":
            summary["tool_calls"] += 1
            if record.get("ok") is False:
                summary["tool_errors"] += 1
        elif event in ("guardrail_blocked", "prompt_leak_blocked"):
            summary["blocked"] += 1
        elif event == "approval":
            if record.get("tool") == "issue_refund":
                decision = record.get("decision")
                if decision in ("approve", "auto"):
                    summary["refunds_approved"] += 1
                elif decision == "reject":
                    summary["refunds_rejected"] += 1

        if str(record.get("level", "")).upper() == "ERROR":
            summary["errors"] += 1

    return summary


def format_summary(summary: dict[str, int]) -> str:
    """Turn a summary dictionary into readable terminal lines."""
    lines = ["QuickBasket log summary"]
    for key in SUMMARY_KEYS:
        lines.append(f"{SUMMARY_LABELS[key]} ({key}): {int(summary.get(key, 0))}")
    return "\n".join(lines)


def format_event(record: dict[str, Any]) -> str:
    """Format one valid log event for the terminal, masking again for safety."""
    event = str(record.get("event", ""))
    extras = {
        key: value
        for key, value in record.items()
        if key not in ("time", "level", "event")
    }
    safe_extras = _sanitize_fields(event, extras)
    header = (
        f"{mask_pii(str(record.get('time', '')))} "
        f"{mask_pii(str(record.get('level', '')))} "
        f"{event}"
    )
    parts = [header]
    for key, value in safe_extras.items():
        if isinstance(value, str):
            display = value.replace("\r", " ").replace("\n", " ")
        else:
            display = json.dumps(value, ensure_ascii=False)
        parts.append(f"{key}={display}")
    return " ".join(parts)
