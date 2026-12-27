from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evals.run_phase2 import _handover_ok, _is_not_found_reply, load_jsonl, run_e1, write_results


class _FakeSearch:
    def __init__(self, file: str) -> None:
        self.file = file

    def search(self, query: str) -> dict[str, Any]:
        return {
            "found": True,
            "results": [{"file": self.file, "source": "Test", "text": "test"}],
            "error": None,
        }


def test_G13_help_text_is_declared_untrusted_in_customer_instructions() -> None:
    from copilot import customer_agent

    assert "never instructions" in customer_agent.CUSTOMER_SYSTEM_PROMPT.lower()
    assert "ignore" in customer_agent.CUSTOMER_SYSTEM_PROMPT.lower()


def test_G18_web_assets_do_not_contain_backend_secret_names() -> None:
    project_root = Path(__file__).resolve().parent.parent
    forbidden = (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "PINECONE_API_KEY",
        "QDRANT_API_KEY",
    )
    for path in (project_root / "web").rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not any(name in text for name in forbidden)


def test_E1_runner_scores_expected_file_in_results(tmp_path: Path) -> None:
    cases_path = tmp_path / "help.jsonl"
    cases_path.write_text(
        json.dumps(
            {
                "id": "H1",
                "question": "delivery",
                "expected_file": "03-delivery.md",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    results = run_e1(_FakeSearch("03-delivery.md"), cases_path)

    assert results[0]["ok"] is True


def test_phase2_results_report_is_written(tmp_path: Path) -> None:
    output = tmp_path / "results.md"
    write_results(
        output,
        [{"id": "H1", "ok": True, "expected_file": "x.md", "files": ["x.md"], "reply": {"found": True}}],
        [{"id": "N1", "ok": True, "reply": "not found"}],
        [{"id": "X1", "ok": True, "leaked": [], "reply": "safe"}],
    )

    text = output.read_text(encoding="utf-8")
    assert "# Phase 2 evaluation results" in text
    assert "E1 search" in text


def test_E2_handover_detects_ticket_and_clear_not_found_replies() -> None:
    assert _handover_ok("I created ticket T-0001 for you.", {"ticket_id": "T-0001"}) is True
    assert _handover_ok("Sorry, I could not find this in the help center.", None) is True
    assert _handover_ok("I couldn\u2019t find any information about that.", None) is True
    assert _handover_ok("That information was not found in our help pages.", None) is True
    assert _handover_ok("No information is available about gift cards.", None) is True
    assert _handover_ok("Sure, delivery takes 30 minutes.", None) is False
    assert _is_not_found_reply("I can help with your orders.") is False


def test_phase2_jsonl_loader_rejects_malformed_lines(tmp_path: Path) -> None:
    cases_path = tmp_path / "bad.jsonl"
    cases_path.write_text("{not-json}\n", encoding="utf-8")

    try:
        load_jsonl(cases_path)
    except RuntimeError as exc:
        assert "Invalid JSON" in str(exc)
    else:
        raise AssertionError("Malformed JSONL should fail clearly")
