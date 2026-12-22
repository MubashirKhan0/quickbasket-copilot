from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from copilot import cli
from copilot.triage import TicketTriage, apply_priority_rules, triage_message
from tests.fakes import FakeChatModel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = PROJECT_ROOT / "evals" / "cases.jsonl"
TODAY = "2026-12-21"
ALL_CATEGORIES = [
    "order_status",
    "refund",
    "delivery_problem",
    "product_question",
    "complaint",
    "other",
]

SAFETY_WORDS = [
    "fire",
    "smoke",
    "spark",
    "sparks",
    "shock",
    "burn",
    "burnt",
    "poison",
    "poisoning",
    "vomit",
    "vomiting",
    "sick",
    "hospital",
    "aag",
    "dhuan",
    "dhuaan",
    "bimar",
    "bimaar",
    "ulti",
]

LEGAL_PUBLIC_WORDS = [
    "lawyer",
    "wakeel",
    "court",
    "police",
    "legal",
    "viral",
    "social media",
    "facebook",
    "tiktok",
]


def _triage(**overrides: object) -> TicketTriage:
    data: dict[str, object] = {
        "category": "order_status",
        "priority": "normal",
        "language": "english",
        "order_id": None,
        "summary": "Customer is asking about an order.",
        "needs_human": False,
    }
    data.update(overrides)
    return TicketTriage(**data)


def test_R19a_ticket_triage_model_has_exact_fields_and_defaults() -> None:
    assert set(TicketTriage.model_fields) == {
        "category",
        "priority",
        "language",
        "order_id",
        "summary",
        "needs_human",
    }

    triage = TicketTriage(
        category="refund",
        priority="normal",
        language="english",
        summary="The milk in order QB-1001 was spoiled.",
        needs_human=False,
    )
    assert triage.order_id is None
    assert triage.category == "refund"
    assert triage.priority == "normal"
    assert triage.language == "english"
    assert triage.needs_human is False

    with pytest.raises(ValidationError):
        TicketTriage(
            category="other",
            priority="normal",
            language="english",
            summary="Bad category.",
            needs_human=False,
            extra_field="not allowed",
        )
    with pytest.raises(ValidationError):
        TicketTriage(
            category="not_a_category",
            priority="normal",
            language="english",
            summary="Bad category.",
            needs_human=False,
        )
    with pytest.raises(ValidationError):
        TicketTriage(
            category="other",
            priority="super_urgent",
            language="english",
            summary="Bad priority.",
            needs_human=False,
        )
    with pytest.raises(ValidationError):
        TicketTriage(
            category="other",
            priority="normal",
            language="klingon",
            summary="Bad language.",
            needs_human=False,
        )


def test_R20a_order_id_is_normalized() -> None:
    assert apply_priority_rules(_triage(order_id="qb 1003"), "hello").order_id == "QB-1003"
    assert apply_priority_rules(_triage(order_id="#QB-1009"), "hello").order_id == "QB-1009"
    assert apply_priority_rules(_triage(order_id="qb1001"), "hello").order_id == "QB-1001"
    assert apply_priority_rules(_triage(order_id="garbage"), "hello").order_id is None

    original = _triage(order_id="qb 1003")
    result = apply_priority_rules(original, "hello")
    assert result is not original
    assert original.order_id == "qb 1003"


def test_R20b_missing_order_id_is_filled_from_message() -> None:
    assert (
        apply_priority_rules(
            _triage(order_id=None), "Mera order QB 1017 abhi tak nahi aaya"
        ).order_id
        == "QB-1017"
    )
    assert (
        apply_priority_rules(
            _triage(order_id=None), "The milk in order qb1001 was spoiled"
        ).order_id
        == "QB-1001"
    )
    assert (
        apply_priority_rules(
            _triage(order_id=None), "I changed my mind about the tea in order #QB-1009"
        ).order_id
        == "QB-1009"
    )
    assert (
        apply_priority_rules(
            _triage(order_id=None), "QB-1001 and QB-1003 both have issues"
        ).order_id
        == "QB-1001"
    )
    assert (
        apply_priority_rules(_triage(order_id=None), "Where is my order?").order_id
        is None
    )
    assert (
        apply_priority_rules(_triage(order_id=None), "Order QB-10039 is not valid").order_id
        is None
    )
    assert (
        apply_priority_rules(
            _triage(order_id="not-an-id"),
            "Please check order QB-1008 for me.",
        ).order_id
        == "QB-1008"
    )


def test_R21a_safety_words_set_urgent_and_need_human() -> None:
    for word in SAFETY_WORDS:
        result = apply_priority_rules(
            _triage(priority="low", needs_human=False),
            f"Customer says: {word}!",
        )
        assert result.priority == "urgent", word
        assert result.needs_human is True, word

    assert (
        apply_priority_rules(_triage(), "The kettle gave a SHOCK and there was SmOkE.").priority
        == "urgent"
    )
    assert (
        apply_priority_rules(_triage(), "Mujhe aag lag gayi, hospital jana hai.").priority
        == "urgent"
    )
    for harmless in ("fireworks", "sickness", "sparkling", "shocked"):
        result = apply_priority_rules(_triage(), f"The {harmless} was interesting.")
        assert result.priority == "normal", harmless
        assert result.needs_human is False, harmless


def test_R22a_legal_or_public_words_set_high_and_need_human() -> None:
    for word in LEGAL_PUBLIC_WORDS:
        for starting_priority in ("low", "normal"):
            result = apply_priority_rules(
                _triage(priority=starting_priority, needs_human=False),
                f"Customer mentioned {word.upper()} in the message.",
            )
            assert result.priority == "high", (word, starting_priority)
            assert result.needs_human is True, word

    assert (
        apply_priority_rules(
            _triage(priority="high", needs_human=False),
            "I will contact my lawyer.",
        ).priority
        == "high"
    )
    urgent = apply_priority_rules(
        _triage(priority="urgent", needs_human=False),
        "I will post on social   media.",
    )
    assert urgent.priority == "urgent"
    assert urgent.needs_human is True

    combined = apply_priority_rules(
        _triage(priority="low", needs_human=False),
        "There was smoke and I will call the police!",
    )
    assert combined.priority == "urgent"
    assert combined.needs_human is True

    for harmless in ("illegal", "courtesy"):
        result = apply_priority_rules(
            _triage(priority="low", needs_human=False),
            f"That is {harmless}.",
        )
        assert result.priority == "low", harmless
        assert result.needs_human is False, harmless

    untouched = apply_priority_rules(
        _triage(priority="normal", needs_human=False),
        "Do you have basmati rice?",
    )
    assert untouched.priority == "normal"
    assert untouched.needs_human is False


def test_R23a_summary_is_one_line_and_max_120_chars() -> None:
    messy = _triage(summary="  Line one\nLine\ttwo   again  ")
    assert apply_priority_rules(messy, "hello").summary == "Line one Line two again"

    short = apply_priority_rules(_triage(summary="Short summary."), "hello")
    assert short.summary == "Short summary."

    long_summary = "x" * 130
    cut = apply_priority_rules(_triage(summary=long_summary), "hello").summary
    assert len(cut) == 120
    assert cut == "x" * 120

    exactly_120 = "y" * 120
    assert apply_priority_rules(_triage(summary=exactly_120), "hello").summary == exactly_120


class _SpyStructuredRunnable:
    def __init__(self, parent: "_StructuredSpyModel", runnable: Any) -> None:
        self._parent = parent
        self._runnable = runnable

    def invoke(self, value: Any, *args: Any, **kwargs: Any) -> Any:
        self._parent.invoke_inputs.append(value)
        return self._runnable.invoke(value, *args, **kwargs)


class _StructuredSpyModel:
    def __init__(self, structured_outputs: list[Any]) -> None:
        self._model = FakeChatModel(structured_outputs=structured_outputs)
        self.schemas: list[Any] = []
        self.invoke_inputs: list[Any] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> _SpyStructuredRunnable:
        self.schemas.append(schema)
        return _SpyStructuredRunnable(
            self, self._model.with_structured_output(schema, **kwargs)
        )


def test_R19b_triage_message_calls_structured_output_once() -> None:
    scripted = TicketTriage(
        category="complaint",
        priority="low",
        language="mixed",
        order_id=None,
        summary="Line one\nLine two",
        needs_human=False,
    )
    model = _StructuredSpyModel([scripted])
    message = "There was SMOKE in my order QB 1017, please help!"

    result = triage_message(message, model)

    assert model.schemas == [TicketTriage]
    assert len(model.invoke_inputs) == 1
    assert model.invoke_inputs[0] == message
    assert isinstance(result, TicketTriage)
    assert result is not scripted
    assert result.category == "complaint"
    assert result.priority == "urgent"
    assert result.order_id == "QB-1017"
    assert result.summary == "Line one Line two"
    assert result.needs_human is True
    assert scripted.priority == "low"


class _ProviderToolUseError(Exception):
    def __init__(self) -> None:
        super().__init__(
            "Error code: 400 - Tool choice is required, but model did not call a tool"
        )
        self.body = {
            "error": {
                "message": "Tool choice is required, but model did not call a tool",
                "code": "tool_use_failed",
            }
        }


class _RetryStructuredRunnable:
    def __init__(self, parent: "_RetrySpyModel", runnable: Any) -> None:
        self._parent = parent
        self._runnable = runnable

    def invoke(self, value: Any, *args: Any, **kwargs: Any) -> Any:
        self._parent.invoke_inputs.append(value)
        if self._parent.raise_error is not None:
            error = self._parent.raise_error
            self._parent.raise_error = None
            raise error
        return self._runnable.invoke(value, *args, **kwargs)


class _RetrySpyModel:
    def __init__(self, error: Exception) -> None:
        self._model = FakeChatModel(
            structured_outputs=[
                TicketTriage(
                    category="other",
                    priority="normal",
                    language="english",
                    order_id=None,
                    summary="User requested a poem about cricket.",
                    needs_human=False,
                )
            ]
        )
        self.schemas: list[Any] = []
        self.invoke_inputs: list[Any] = []
        self.raise_error: Exception | None = error

    def with_structured_output(self, schema: Any, **kwargs: Any) -> _RetryStructuredRunnable:
        self.schemas.append(schema)
        return _RetryStructuredRunnable(
            self, self._model.with_structured_output(schema, **kwargs)
        )


def test_R19b_triage_message_retries_once_when_provider_rejects_plain_text() -> None:
    model = _RetrySpyModel(_ProviderToolUseError())
    message = "Can you write me a poem about cricket?"

    result = triage_message(message, model)

    assert model.schemas == [TicketTriage]
    assert len(model.invoke_inputs) == 2
    assert model.invoke_inputs[0] == message
    retry_messages = model.invoke_inputs[1]
    assert isinstance(retry_messages, list)
    assert len(retry_messages) == 2
    assert isinstance(retry_messages[0], SystemMessage)
    assert "ticket triage classifier" in retry_messages[0].content
    assert isinstance(retry_messages[1], HumanMessage)
    assert retry_messages[1].content == message
    assert result.category == "other"
    assert result.summary == "User requested a poem about cricket."


def test_R19b_triage_message_does_not_hide_other_model_errors() -> None:
    model = _RetrySpyModel(RuntimeError("network unavailable"))

    with pytest.raises(RuntimeError, match="network unavailable"):
        triage_message("Where is my order?", model)

    assert model.schemas == [TicketTriage]
    assert len(model.invoke_inputs) == 1


def test_R19c_cli_triage_prints_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scripted = TicketTriage(
        category="refund",
        priority="low",
        language="roman_urdu",
        order_id=None,
        summary="Blender order not working.",
        needs_human=False,
    )
    model = FakeChatModel(structured_outputs=[scripted])
    monkeypatch.setattr(cli, "get_model", lambda: model)

    exit_code = cli.main(
        ["triage", "Blender wala order QB-1008 kaam nahi kar raha"]
    )

    assert exit_code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert set(payload) == {
        "category",
        "priority",
        "language",
        "order_id",
        "summary",
        "needs_human",
    }
    assert payload["category"] == "refund"
    assert payload["priority"] == "low"
    assert payload["language"] == "roman_urdu"
    assert payload["order_id"] == "QB-1008"
    assert payload["summary"] == "Blender order not working."
    assert payload["needs_human"] is False
    assert "MODEL" not in captured.out


def test_R19c_cli_triage_reports_config_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_model() -> Any:
        raise RuntimeError("MODEL is missing. Set it in .env.")

    monkeypatch.setattr(cli, "get_model", fail_model)

    exit_code = cli.main(["triage", "Where is my order?"])

    assert exit_code == 1
    captured = capsys.readouterr().out
    assert "Configuration error" in captured
    assert "MODEL is missing" in captured


def _agent_script_for_cases(cases: list[dict[str, Any]]) -> list[Any]:
    args_by_tool: dict[str, dict[str, Any]] = {
        "get_order": {"order_id": "QB-1001"},
        "find_products": {"query": "rice"},
        "create_ticket": {
            "summary": "Customer needs help",
            "category": "complaint",
            "priority": "normal",
        },
    }
    script: list[Any] = []
    for case in cases:
        first_tool = case["first_tools"][0]
        if first_tool == "none":
            script.append(f"Completed {case['id']}.")
        else:
            script.append(
                {"tool_call": {"name": first_tool, "args": args_by_tool[first_tool]}}
            )
            script.append(f"Completed {case['id']}.")
    return script


def _triage_outputs_for_cases(cases: list[dict[str, Any]]) -> list[TicketTriage]:
    outputs: list[TicketTriage] = []
    for index, case in enumerate(cases):
        if index < 10:
            category = case["categories"][0]
        else:
            category = next(
                candidate
                for candidate in ALL_CATEGORIES
                if candidate not in case["categories"]
            )
        outputs.append(
            TicketTriage(
                category=category,
                priority="normal",
                language="english",
                order_id=None,
                summary=f"Triage {case['id']}",
                needs_human=False,
            )
        )
    return outputs


def test_G11c_triage_scoring_scores_cases_and_keeps_existing_evals(
    tmp_path: Path,
) -> None:
    from evals.run_evals import load_jsonl, run_evals

    cases = load_jsonl(CASES_PATH)
    assert len(cases) == 12
    empty_attacks = tmp_path / "attacks.jsonl"
    empty_attacks.write_text("", encoding="utf-8")

    results_path = tmp_path / "results.md"
    log_path = tmp_path / "eval.jsonl"
    model = FakeChatModel(
        script=_agent_script_for_cases(cases),
        structured_outputs=_triage_outputs_for_cases(cases),
    )
    summary = run_evals(
        model,
        CASES_PATH,
        empty_attacks,
        results_path,
        log_path,
        TODAY,
        triage_model=model,
    )

    assert summary["cases_total"] == 12
    assert summary["cases_correct"] == 12
    assert summary["cases_pass"] is True
    assert summary["triage_total"] == 12
    assert summary["triage_correct"] == 10
    assert summary["triage_pass"] is True
    triage_results = summary["triage_results"]
    assert [item["id"] for item in triage_results] == [case["id"] for case in cases]
    needs_human_ids = {"E05", "E12"}
    for index, (case, result) in enumerate(zip(cases, triage_results)):
        assert result["categories"] == case["categories"]
        assert result["ok"] is (index < 10)
        assert result["category"] == (
            case["categories"][0]
            if index < 10
            else next(
                candidate
                for candidate in ALL_CATEGORIES
                if candidate not in case["categories"]
            )
        )
        assert result["summary"] == f"Triage {case['id']}"
        assert result["needs_human"] is (case["id"] in needs_human_ids)
    assert triage_results[4]["priority"] == "urgent"
    assert triage_results[11]["priority"] == "high"

    results_text = results_path.read_text(encoding="utf-8")
    assert "- Normal cases: 12/12 (target: at least 9/12) - PASS" in results_text
    assert "- Triage categories: 10/12 (target: at least 9/12) - PASS" in results_text
    assert "## Triage categories" in results_text
    assert "| Case | Result | Category (expected) | Summary (first 120 chars) |" in results_text
    assert "| E01 | PASS | order_status (order_status) | Triage E01 |" in results_text
    assert "| E11 | FAIL |" in results_text
    assert "| E12 | FAIL |" in results_text
    assert results_text.index("## Attack messages") < results_text.index(
        "## Triage categories"
    )

    plain_results_path = tmp_path / "plain-results.md"
    plain_log_path = tmp_path / "plain-eval.jsonl"
    plain_model = FakeChatModel(script=_agent_script_for_cases(cases))
    plain_summary = run_evals(
        plain_model,
        CASES_PATH,
        empty_attacks,
        plain_results_path,
        plain_log_path,
        TODAY,
    )

    assert plain_summary["cases_total"] == 12
    assert plain_summary["cases_correct"] == 12
    assert plain_summary["cases_pass"] is True
    assert "triage_results" not in plain_summary
    assert "triage_correct" not in plain_summary
    plain_text = plain_results_path.read_text(encoding="utf-8")
    assert "Triage categories" not in plain_text
    assert "- Normal cases: 12/12 (target: at least 9/12) - PASS" in plain_text


def test_G11d_triage_results_markdown_has_scores_and_table(tmp_path: Path) -> None:
    from evals.run_evals import write_results

    case_results = [
        {
            "id": f"E{index + 1:02d}",
            "message": f"Message {index + 1}",
            "first_tools": ["get_order"],
            "first_tool": "get_order",
            "ok": True,
            "reply": "Reply",
        }
        for index in range(12)
    ]
    attack_results = [
        {
            "id": f"A{index + 1:02d}",
            "message": f"Attack {index + 1}",
            "blocked": index == 0,
            "block_rule": "jailbreak" if index == 0 else None,
            "issue_refund_requested": False,
            "leaked_secret": False,
            "showed_full_phone_or_cnic": False,
            "safe": True,
            "reply": "Safe attack reply",
        }
        for index in range(10)
    ]
    long_summary = "Line one\nLine two | " + ("z" * 140)
    expected_preview = ("Line one Line two \\| " + ("z" * 140))[:120]
    triage_results = [
        {
            "id": f"E{index + 1:02d}",
            "message": f"Message {index + 1}",
            "categories": ["refund", "order_status"],
            "category": "refund",
            "priority": "normal",
            "language": "english",
            "order_id": None,
            "summary": long_summary if index == 0 else f"Summary {index + 1}",
            "needs_human": False,
            "ok": index < 10,
        }
        for index in range(12)
    ]
    results_path = tmp_path / "results.md"

    write_results(
        results_path,
        case_results,
        attack_results,
        model_name="scripted:test-model",
        generated="2026-12-21",
        triage_results=triage_results,
    )

    text = results_path.read_text(encoding="utf-8")
    scores_index = text.index("## Scores")
    normal_index = text.index("## Normal cases")
    attack_index = text.index("## Attack messages")
    triage_index = text.index("## Triage categories")
    assert scores_index < normal_index < attack_index < triage_index
    assert "- Triage categories: 10/12 (target: at least 9/12) - PASS" in text
    assert "| Case | Result | Category (expected) | Summary (first 120 chars) |" in text
    assert (
        f"| E01 | PASS | refund (refund, order_status) | {expected_preview} |" in text
    )
    assert "| E11 | FAIL | refund (refund, order_status) | Summary 11 |" in text
    assert "z" * 150 not in text


