from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from copilot import cli
from copilot.triage import TicketTriage, apply_priority_rules, triage_message
from tests.fakes import FakeChatModel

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

