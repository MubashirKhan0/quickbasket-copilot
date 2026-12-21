import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest

from copilot.cli import main, run_logs
from copilot.logs import (
    LogWriteError,
    format_event,
    format_summary,
    log_event,
    read_log_events,
    safe_log_event,
    summarize_logs,
)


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


# ---------------------------------------------------------------------------
# L5-b, L6: failed tool calls and approval events
# ---------------------------------------------------------------------------

def test_L5b_failed_tool_call_logs_ok_false_and_counts_error(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    log_event(log_path, "tool_call", tool="get_order", args={"order_id": "QB-1001"}, ok=True, ms=2)
    failed = log_event(
        log_path,
        "tool_call",
        tool="issue_refund",
        args={"order_id": "QB-1003", "sku": "E-401", "reason": "damaged"},
        ok=False,
        ms=5,
    )

    assert failed["ok"] is False
    summary = summarize_logs(log_path)
    assert summary["tool_calls"] == 2
    assert summary["tool_errors"] == 1


def test_L6a_approval_events_logged_and_counted(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    approved = log_event(
        log_path,
        "approval",
        tool="issue_refund",
        decision="approve",
        reason="staff approved",
    )
    auto = log_event(
        log_path,
        "approval",
        tool="issue_refund",
        decision="auto",
        reason="automatic rule",
    )
    rejected = log_event(
        log_path,
        "approval",
        tool="issue_refund",
        decision="reject",
        reason="outside policy",
    )

    lines = _lines(log_path)
    assert lines[0]["level"] == "INFO"
    assert approved["tool"] == "issue_refund"
    assert approved["decision"] == "approve"
    assert approved["reason"] == "staff approved"
    assert auto["decision"] == "auto"
    assert rejected["reason"] == "outside policy"

    summary = summarize_logs(log_path)
    assert summary["refunds_approved"] == 2
    assert summary["refunds_rejected"] == 1


# ---------------------------------------------------------------------------
# L7: log summary
# ---------------------------------------------------------------------------

def test_L7a_summary_counts_all_event_types(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    log_event(log_path, "message_in", text="one", chars=3)
    log_event(log_path, "message_in", text="two", chars=3)
    log_event(log_path, "message_out", text="reply")
    log_event(log_path, "tool_call", tool="get_order", args={}, ok=True, ms=1)
    log_event(log_path, "tool_call", tool="find_products", args={}, ok=True, ms=1)
    log_event(log_path, "tool_call", tool="create_ticket", args={}, ok=False, ms=1)
    log_event(log_path, "guardrail_blocked", rule="jailbreak", text="bad")
    log_event(log_path, "prompt_leak_blocked")
    log_event(log_path, "approval", tool="issue_refund", decision="approve", reason="ok")
    log_event(log_path, "approval", tool="issue_refund", decision="auto", reason="rule")
    log_event(log_path, "approval", tool="issue_refund", decision="reject", reason="no")
    log_event(log_path, "approval", tool="create_ticket", decision="approve", reason="ignored")
    log_event(log_path, "error", where="tool", error="boom")

    summary = summarize_logs(log_path)

    assert summary == {
        "messages_in": 2,
        "messages_out": 1,
        "tool_calls": 3,
        "tool_errors": 1,
        "blocked": 2,
        "refunds_approved": 2,
        "refunds_rejected": 1,
        "errors": 1,
    }
    assert list(summary.keys()) == [
        "messages_in",
        "messages_out",
        "tool_calls",
        "tool_errors",
        "blocked",
        "refunds_approved",
        "refunds_rejected",
        "errors",
    ]


def test_L7b_missing_log_file_summary_is_zeros(tmp_path: Path) -> None:
    summary = summarize_logs(tmp_path / "does-not-exist" / "copilot.jsonl")

    assert summary == {
        "messages_in": 0,
        "messages_out": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "blocked": 0,
        "refunds_approved": 0,
        "refunds_rejected": 0,
        "errors": 0,
    }


def test_L7c_summary_ignores_other_tools_and_unknown_decisions(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"

    log_event(log_path, "approval", tool="create_ticket", decision="approve", reason="ok")
    log_event(log_path, "approval", tool="get_order", decision="auto", reason="ok")
    log_event(log_path, "approval", tool="issue_refund", decision="maybe", reason="unknown")
    log_event(log_path, "approval", tool="issue_refund", decision="reject", reason="real")
    log_event(log_path, "approval", tool="issue_refund", decision="approve", reason="real")

    summary = summarize_logs(log_path)
    assert summary["refunds_approved"] == 1
    assert summary["refunds_rejected"] == 1
    assert summary["tool_calls"] == 0
    assert summary["blocked"] == 0


def test_L7d_summary_skips_blank_and_malformed_lines(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    log_event(log_path, "message_in", text="first", chars=5)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("\n")
        handle.write("{this is not json\n")
        handle.write("[1, 2, 3]\n")
        handle.write("   \n")
        handle.write('"just a string"\n')
    log_event(log_path, "message_out", text="second")
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("{broken again\n")
    log_event(log_path, "error", where="store", error="failed")

    summary = summarize_logs(log_path)
    assert summary["messages_in"] == 1
    assert summary["messages_out"] == 1
    assert summary["errors"] == 1

    events = read_log_events(log_path)
    assert [event["event"] for event in events] == ["message_in", "message_out", "error"]


# ---------------------------------------------------------------------------
# R39, L8: safe recent-lines view and terminal log commands
# ---------------------------------------------------------------------------

def test_R39a_recent_lines_skip_invalid_records_and_mask_data(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    secret = "gsk-display-secret"
    log_event(
        log_path,
        "message_in",
        thread_id="t-1",
        text=f"Call {PHONE} or email {EMAIL}",
        chars=60,
    )
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("\n")
        handle.write("{malformed json\n")
        handle.write(json.dumps([1, 2, 3]) + "\n")
        handle.write(
            json.dumps(
                {
                    "time": "2026-12-21T10:00:00",
                    "level": "INFO",
                    "event": "tool_call",
                    "thread_id": "t-1",
                    "tool": "get_order",
                    "args": {
                        "phone": PHONE,
                        "email": EMAIL,
                        "api_key": secret,
                    },
                    "ok": True,
                    "ms": 2,
                }
            )
            + "\n"
        )
        handle.write('{"time": "2026-12-21T10:00:01", "level": "INFO"}\n')
        handle.write("{broken\n")
    log_event(log_path, "message_out", thread_id="t-1", text="All done")

    output_lines: list[str] = []
    run_logs(log_path, last=20, output_fn=output_lines.append)
    output = "\n".join(output_lines)

    assert len(output_lines) == 3
    assert "message_in" in output_lines[0]
    assert "tool_call" in output_lines[1]
    assert "message_out" in output_lines[2]
    assert "malformed" not in output
    assert "[1, 2, 3]" not in output
    assert PHONE not in output
    assert EMAIL not in output
    assert secret not in output
    assert "[PHONE]" in output
    assert "[EMAIL]" in output
    assert "[REDACTED]" in output
    assert "All done" in output

    events = read_log_events(log_path)
    assert len(events) == 3
    formatted = format_event(events[1])
    assert "tool_call" in formatted
    assert "get_order" in formatted
    assert PHONE not in formatted and EMAIL not in formatted and secret not in formatted


def test_L8a_summary_command_prints_readable_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = tmp_path / "copilot.jsonl"
    log_event(log_path, "message_in", text="hello", chars=5)
    log_event(log_path, "message_out", text="hi")
    log_event(log_path, "tool_call", tool="get_order", args={}, ok=True, ms=1)
    log_event(log_path, "tool_call", tool="create_ticket", args={}, ok=False, ms=1)
    log_event(log_path, "guardrail_blocked", rule="jailbreak", text="bad")
    log_event(log_path, "approval", tool="issue_refund", decision="approve", reason="ok")
    log_event(log_path, "approval", tool="issue_refund", decision="reject", reason="no")
    log_event(log_path, "error", where="tool", error="boom")

    collected: list[str] = []
    run_logs(log_path, output_fn=collected.append)
    text = "\n".join(collected)
    lower = text.lower()
    for label in (
        "messages in",
        "messages out",
        "tool calls",
        "tool errors",
        "blocked",
        "refunds approved",
        "refunds rejected",
        "errors",
    ):
        assert label in lower
    assert "messages_in): 1" in lower
    assert "messages_out): 1" in lower
    assert "tool_calls): 2" in lower
    assert "tool_errors): 1" in lower
    assert "blocked): 1" in lower
    assert "refunds_approved): 1" in lower
    assert "refunds_rejected): 1" in lower
    assert "errors): 1" in lower

    exit_code = main(["logs", "--log-path", str(log_path)])
    assert exit_code == 0
    out = capsys.readouterr().out
    assert "messages_in): 1" in out.lower()
    assert "tool_calls): 2" in out.lower()
    assert format_summary(summarize_logs(log_path)) == "\n".join(collected)


def test_L8b_last_20_command_shows_last_20_masked_lines(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    for index in range(1, 31):
        log_event(
            log_path,
            "tool_call",
            thread_id="t-last",
            tool="get_order",
            args={"order_id": f"QB-{1000 + index}", "index": index, "phone": PHONE},
            ok=True,
            ms=index,
        )

    output_lines: list[str] = []
    run_logs(log_path, last=20, output_fn=output_lines.append)

    assert len(output_lines) == 20
    assert '"index": 11' in output_lines[0]
    assert '"index": 30' in output_lines[-1]
    assert '"index": 10' not in "\n".join(output_lines)
    assert all("tool_call" in line for line in output_lines)
    assert all("INFO" in line for line in output_lines)
    assert all("get_order" in line for line in output_lines)
    assert all("202" in line for line in output_lines)
    assert PHONE not in "\n".join(output_lines)
    assert "[PHONE]" in output_lines[0]
    indices = [
        int(line.split('"index": ')[1].split(",")[0].split("}")[0])
        for line in output_lines
    ]
    assert indices == list(range(11, 31))

    # The CLI command uses the same last-N valid-lines logic.
    monkey_patch_args = ["logs", "--log-path", str(log_path), "--last", "20"]
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        exit_code = main(monkey_patch_args)
    assert exit_code == 0
    cli_lines = [line for line in buffer.getvalue().splitlines() if line.strip()]
    assert len(cli_lines) == 20
    assert '"index": 11' in cli_lines[0]


def test_L8c_missing_log_file_commands_explain_clearly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "no-logs-yet" / "copilot.jsonl"

    collected: list[str] = []
    run_logs(missing, output_fn=collected.append)
    assert len(collected) == 1
    assert "No log file found yet." in collected[0]

    collected_last: list[str] = []
    run_logs(missing, last=20, output_fn=collected_last.append)
    assert len(collected_last) == 1
    assert "No log file found yet." in collected_last[0]

    capsys.readouterr()
    assert main(["logs", "--log-path", str(missing)]) == 0
    summary_out = capsys.readouterr().out
    assert "No log file found yet." in summary_out

    assert main(["logs", "--log-path", str(missing), "--last", "10"]) == 0
    last_out = capsys.readouterr().out
    assert "No log file found yet." in last_out


# ---------------------------------------------------------------------------
# L3: message and tool events logged during a real agent run
# ---------------------------------------------------------------------------

def test_L3a_message_in_is_logged_masked_with_chars(tmp_path: Path) -> None:
    from copilot.agent import build_agent
    from copilot.store import Store
    from tests.fakes import FakeChatModel

    log_path = tmp_path / "copilot.jsonl"
    text = f"Please call me on {PHONE} about order QB-1001"
    model = FakeChatModel(["Checking that order."])
    agent = build_agent(model, Store(today="2026-12-21"), log_path=log_path)
    agent.invoke(
        {"messages": [{"role": "user", "content": text}]},
        config={"configurable": {"thread_id": "thread-l3a"}},
    )

    events = read_log_events(log_path)
    message_in = next(event for event in events if event["event"] == "message_in")
    assert message_in["level"] == "INFO"
    assert message_in["thread_id"] == "thread-l3a"
    assert message_in["chars"] == len(text)
    assert "[PHONE]" in message_in["text"]
    assert PHONE not in message_in["text"]
    raw = log_path.read_text(encoding="utf-8")
    assert PHONE not in raw


def test_L3b_message_out_is_logged_masked(tmp_path: Path) -> None:
    from copilot.agent import build_agent
    from copilot.store import Store
    from tests.fakes import FakeChatModel

    log_path = tmp_path / "copilot.jsonl"
    reply = f"Please email us at {EMAIL} for help."
    model = FakeChatModel([reply])
    agent = build_agent(model, Store(today="2026-12-21"), log_path=log_path)
    agent.invoke(
        {"messages": [{"role": "user", "content": "How do I contact support?"}]},
        config={"configurable": {"thread_id": "thread-l3b"}},
    )

    events = read_log_events(log_path)
    message_out = next(event for event in events if event["event"] == "message_out")
    assert message_out["level"] == "INFO"
    assert message_out["thread_id"] == "thread-l3b"
    assert "[EMAIL]" in message_out["text"]
    assert EMAIL not in message_out["text"]
    assert message_out["actor"] == "assistant"
    raw = log_path.read_text(encoding="utf-8")
    assert EMAIL not in raw


def test_L3c_tool_call_logs_name_masked_args_ok_and_ms(tmp_path: Path) -> None:
    from copilot.agent import build_agent
    from copilot.store import Store
    from tests.fakes import FakeChatModel

    log_path = tmp_path / "copilot.jsonl"
    model = FakeChatModel(
        [
            {
                "tool_call": {
                    "name": "create_ticket",
                    "args": {
                        "summary": f"Call customer at {PHONE}",
                        "category": "complaint",
                        "priority": "normal",
                    },
                }
            },
            "Ticket T-0001 created.",
        ]
    )
    agent = build_agent(model, Store(today="2026-12-21"), log_path=log_path)
    agent.invoke(
        {"messages": [{"role": "user", "content": "Create a complaint ticket"}]},
        config={"configurable": {"thread_id": "thread-l3c"}},
    )

    events = read_log_events(log_path)
    tool_event = next(event for event in events if event["event"] == "tool_call")
    assert tool_event["level"] == "INFO"
    assert tool_event["thread_id"] == "thread-l3c"
    assert tool_event["tool"] == "create_ticket"
    assert tool_event["ok"] is True
    assert isinstance(tool_event["ms"], (int, float)) and tool_event["ms"] >= 0
    assert tool_event["args"]["category"] == "complaint"
    assert "[PHONE]" in tool_event["args"]["summary"]
    assert PHONE not in json.dumps(tool_event["args"])
    raw = log_path.read_text(encoding="utf-8")
    assert PHONE not in raw
