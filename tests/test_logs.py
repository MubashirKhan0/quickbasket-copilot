import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest

from copilot.logs import LogWriteError, log_event, safe_log_event


def _lines(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# ---------------------------------------------------------------------------
# L1: one JSONL file created automatically, appending records
# ---------------------------------------------------------------------------

def test_L1a_log_creates_folder_and_valid_json(tmp_path: Path) -> None:
    log_path = tmp_path / "missing" / "folder" / "copilot.jsonl"
    assert not log_path.parent.exists()

    record = log_event(log_path, "tool_call", tool="get_order", ok=True, ms=2)

    assert log_path.exists()
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["event"] == "tool_call"
    assert parsed["tool"] == "get_order"
    assert record == parsed


def test_L1b_two_events_append_two_lines_and_return_records(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "copilot.jsonl"

    first = log_event(log_path, "message_in", thread_id="t1", text="hello", chars=5)
    second = log_event(log_path, "message_out", thread_id="t1", text="hi")

    lines = _lines(log_path)
    assert len(lines) == 2
    assert lines[0]["event"] == "message_in"
    assert lines[1]["event"] == "message_out"
    assert first["event"] == "message_in"
    assert second["event"] == "message_out"
    assert first["time"] == lines[0]["time"]
    assert second["time"] == lines[1]["time"]


# ---------------------------------------------------------------------------
# L2: time, level, event and thread_id
# ---------------------------------------------------------------------------

def test_L2a_line_has_iso_time_default_level_and_event(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    log_event(log_path, "message_out", text="hello")

    line = _lines(log_path)[0]
    assert isinstance(line["time"], str)
    parsed_time = datetime.fromisoformat(line["time"])
    assert parsed_time.year >= 2024
    assert line["level"] == "INFO"
    assert line["event"] == "message_out"
    assert line["text"] == "hello"


def test_L2b_line_includes_thread_id(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    log_event(log_path, "message_out", thread_id="chat-42", text="hello")
    log_event(log_path, "message_out", text="no chat id")

    lines = _lines(log_path)
    assert lines[0]["thread_id"] == "chat-42"
    assert "thread_id" not in lines[1]


# ---------------------------------------------------------------------------
# L3-d: supported event levels and required fields
# ---------------------------------------------------------------------------

def test_L3d_supported_events_use_required_levels_and_fields(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    log_event(log_path, "message_in", text="hello", chars=5)
    log_event(log_path, "message_out", text="hi")
    log_event(log_path, "tool_call", tool="get_order", args={"order_id": "QB-1001"}, ok=True, ms=1)
    log_event(log_path, "approval", tool="issue_refund", decision="approve", reason="staff approved")
    log_event(log_path, "guardrail_blocked", rule="jailbreak", text="ignore rules")
    log_event(log_path, "prompt_leak_blocked")
    log_event(log_path, "chat_flagged", ticket_id="T-0001")
    log_event(log_path, "error", where="tool", error="boom")

    lines = _lines(log_path)
    events = {line["event"]: line for line in lines}

    assert events["message_in"]["level"] == "INFO"
    assert {"text", "chars"} <= events["message_in"].keys()
    assert events["message_out"]["level"] == "INFO"
    assert "text" in events["message_out"]
    assert events["tool_call"]["level"] == "INFO"
    assert {"tool", "args", "ok", "ms"} <= events["tool_call"].keys()
    assert events["approval"]["level"] == "INFO"
    assert {"tool", "decision", "reason"} <= events["approval"].keys()
    assert events["guardrail_blocked"]["level"] == "WARNING"
    assert {"rule", "text"} <= events["guardrail_blocked"].keys()
    assert events["prompt_leak_blocked"]["level"] == "WARNING"
    assert events["chat_flagged"]["level"] == "WARNING"
    assert "ticket_id" in events["chat_flagged"]
    assert events["error"]["level"] == "ERROR"
    assert {"where", "error"} <= events["error"].keys()


# ---------------------------------------------------------------------------
# L4, R36: personal data masking, truncation and secret redaction
# ---------------------------------------------------------------------------

PHONE = "0300-1234567"
PHONE_PLAIN = "03001234567"
CNIC = "42101-1234567-1"
CNIC_PLAIN = "4210112345671"
EMAIL = "ayesha.customer@example.com"
CARD = "4111 1111 1111 1111"
CARD_PLAIN = "4111111111111111"


def test_L4a_all_pii_is_masked_in_nested_values(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    text = f"Call {PHONE} or {PHONE_PLAIN}, CNIC {CNIC} / {CNIC_PLAIN}, email {EMAIL}, card {CARD} / {CARD_PLAIN}"

    record = log_event(
        log_path,
        "message_in",
        text=text,
        chars=len(text),
        nested={
            "note": f"phone {PHONE}, email {EMAIL}",
            "items": [
                {"cnic": CNIC, "card": CARD},
                f"plain {PHONE_PLAIN} and {EMAIL}",
            ],
        },
    )

    raw = log_path.read_text(encoding="utf-8")
    for secret_pii in (PHONE, PHONE_PLAIN, CNIC, CNIC_PLAIN, EMAIL, CARD, CARD_PLAIN):
        assert secret_pii not in raw

    assert record["text"].count("[PHONE]") == 2
    assert record["text"].count("[CNIC]") == 2
    assert record["text"].count("[EMAIL]") == 1
    assert record["text"].count("[CARD]") == 2
    nested = record["nested"]
    assert nested["note"] == "phone [PHONE], email [EMAIL]"
    assert nested["items"][0] == {"cnic": "[CNIC]", "card": "[CARD]"}
    assert nested["items"][1] == "plain [PHONE] and [EMAIL]"


def test_L4b_message_text_is_capped_at_500_and_blocked_at_200(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    long_message = "a" * 700
    msg_record = log_event(log_path, "message_in", text=long_message, chars=700)
    assert len(msg_record["text"]) <= 500
    assert len(msg_record["text"]) == 500
    assert msg_record["chars"] == 700

    exact_500 = "b" * 500
    assert log_event(log_path, "message_out", text=exact_500)["text"] == exact_500
    assert len(log_event(log_path, "message_out", text="c" * 501)["text"]) == 500

    long_blocked = "d" * 300
    blocked_record = log_event(
        log_path, "guardrail_blocked", rule="jailbreak", text=long_blocked
    )
    assert len(blocked_record["text"]) == 200

    exact_200 = "e" * 200
    assert (
        log_event(log_path, "guardrail_blocked", rule="too_long", text=exact_200)["text"]
        == exact_200
    )
    assert (
        len(
            log_event(log_path, "guardrail_blocked", rule="too_long", text="f" * 201)[
                "text"
            ]
        )
        == 200
    )

    stored = _lines(log_path)
    assert len(stored[0]["text"]) == 500
    assert stored[0]["chars"] == 700
    assert len(stored[3]["text"]) == 200


def test_L4c_secret_values_never_appear_in_log(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    secret = "gsk-very-secret-api-key-12345"
    password = "my-hunter2-password"
    token = "bearer-token-abcdef"

    record = log_event(
        log_path,
        "error",
        where="config",
        error="request failed",
        api_key=secret,
        nested={
            "password": password,
            "headers": {"Authorization": f"Bearer {token}"},
            "safe": "visible",
        },
        attempts=[
            {"access_token": token, "note": "keep me"},
            {"secret": secret},
        ],
    )

    raw = log_path.read_text(encoding="utf-8")
    assert secret not in raw
    assert password not in raw
    assert token not in raw
    assert record["api_key"] == "[REDACTED]"
    assert record["nested"]["password"] == "[REDACTED]"
    assert record["nested"]["headers"]["Authorization"] == "[REDACTED]"
    assert record["nested"]["safe"] == "visible"
    assert record["attempts"][0]["access_token"] == "[REDACTED]"
    assert record["attempts"][0]["note"] == "keep me"
    assert record["attempts"][1]["secret"] == "[REDACTED]"


def test_R36a_nested_pii_and_secret_values_are_masked(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    secret = "sk-live-987654321"

    record = log_event(
        log_path,
        "message_in",
        thread_id="t-1",
        text=f"Reach me at {EMAIL}",
        chars=30,
        context={
            "deep": {
                "level": 2,
                "contacts": [
                    {"phone": PHONE, "label": f"call {PHONE_PLAIN}"},
                    [f"email {EMAIL}", {"card": CARD_PLAIN}],
                ],
                "api_key": secret,
            }
        },
        password="pass-123",
        token="tok-456",
        authorization="Bearer abc",
        secret=secret,
    )

    raw = log_path.read_text(encoding="utf-8")
    for leaked in (EMAIL, PHONE, PHONE_PLAIN, CARD_PLAIN, secret, "pass-123", "tok-456", "Bearer abc"):
        assert leaked not in raw

    deep = record["context"]["deep"]
    assert deep["level"] == 2
    assert deep["api_key"] == "[REDACTED]"
    assert deep["contacts"][0]["phone"] == "[PHONE]"
    assert deep["contacts"][0]["label"] == "call [PHONE]"
    assert deep["contacts"][1] == ["email [EMAIL]", {"card": "[CARD]"}]
    assert record["password"] == "[REDACTED]"
    assert record["token"] == "[REDACTED]"
    assert record["authorization"] == "[REDACTED]"
    assert record["secret"] == "[REDACTED]"


# ---------------------------------------------------------------------------
# L5-a: tool call logging fields
# ---------------------------------------------------------------------------

def test_L5a_successful_tool_call_logs_ok_true_and_ms(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    record = log_event(
        log_path,
        "tool_call",
        thread_id="t-9",
        tool="get_order",
        args={"order_id": "QB-1001", "contact": PHONE},
        ok=True,
        ms=4,
    )

    assert record["ok"] is True
    assert isinstance(record["ms"], int) and record["ms"] >= 0
    assert record["args"] == {"order_id": "QB-1001", "contact": "[PHONE]"}
    stored = _lines(log_path)[0]
    assert stored["tool"] == "get_order"
    assert stored["ok"] is True
    assert stored["ms"] == 4
    assert PHONE not in log_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# R37: log write failure is reported safely
# ---------------------------------------------------------------------------

def test_R37a_log_write_failure_is_not_reported_as_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    destination = tmp_path / "unwritable"
    destination.mkdir()
    secret = "gsk-should-never-print"
    phone = PHONE

    with pytest.raises(LogWriteError) as excinfo:
        log_event(
            destination,
            "message_in",
            text=f"Call me at {phone}",
            api_key=secret,
        )

    error_text = str(excinfo.value)
    assert secret not in error_text
    assert phone not in error_text

    result = safe_log_event(
        destination,
        "message_in",
        text=f"Call me at {phone}",
        api_key=secret,
    )
    assert result is None

    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert secret not in output
    assert phone not in output
    assert output.strip() != ""
    assert "log" in output.lower()


# ---------------------------------------------------------------------------
# R38: concurrent writes keep each JSON line intact
# ---------------------------------------------------------------------------

def test_R38a_concurrent_log_writes_keep_json_lines_intact(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "copilot.jsonl"
    total = 24
    barrier = threading.Barrier(total)

    def write_event(index: int) -> dict:
        barrier.wait(timeout=5)
        return log_event(
            log_path,
            "tool_call",
            thread_id=f"thread-{index}",
            tool="get_order",
            args={"order_id": f"QB-{1001 + index}", "index": index},
            ok=True,
            ms=index,
        )

    with ThreadPoolExecutor(max_workers=total) as pool:
        records = list(pool.map(write_event, range(total)))

    assert len(records) == total
    raw = log_path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    assert len(lines) == total
    parsed = [json.loads(line) for line in lines]
    assert sorted(line["args"]["index"] for line in parsed) == list(range(total))
    assert all(line["event"] == "tool_call" for line in parsed)
    assert all(line["tool"] == "get_order" for line in parsed)
