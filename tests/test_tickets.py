from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from copilot import cli
import copilot.tickets as tickets_module
from copilot.logs import read_log_events
from copilot.store import Store
from copilot.tickets import (
    MOVES,
    REASONS,
    STATUSES,
    TicketDesk,
    approve_refund_ticket,
    detect_handover,
    reject_refund_ticket,
)
from copilot.triage import TicketTriage
from tests.fakes import FakeChatModel

TODAY = "2026-12-21"
TICKET_FIELDS = {
    "ticket_id",
    "customer_id",
    "order_id",
    "category",
    "priority",
    "status",
    "reason",
    "summary",
    "chat_summary",
    "created_at",
    "updated_at",
    "staff_reply",
    "internal_note",
    "refund",
}


def _triage(
    *,
    category: str = "other",
    priority: str = "low",
    order_id: str | None = None,
    summary: str = "Triaged summary",
    needs_human: bool = False,
) -> TicketTriage:
    return TicketTriage(
        category=category,  # type: ignore[arg-type]
        priority=priority,  # type: ignore[arg-type]
        language="english",
        order_id=order_id,
        summary=summary,
        needs_human=needs_human,
    )


# ---------------------------------------------------------------------------
# T1 / X3: SQLite persistence for tickets, refunds and Phase 1 store tickets
# ---------------------------------------------------------------------------


def test_T1_ticket_persists_across_desk_instances_and_numbering_continues(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "nested" / "folder" / "quickbasket.db"
    desk = TicketDesk(db_path=db_path)
    first = desk.create(
        customer_id="C-101",
        reason="asked_for_human",
        summary="Customer asked for a person",
        chat_summary="I want to talk to a human",
    )
    assert first == {
        "ok": True,
        "ticket_id": "T-0001",
        "status": "open",
        "existing": False,
    }
    assert db_path.exists()

    reopened = TicketDesk(db_path=db_path)
    loaded = reopened.get("T-0001")
    assert loaded is not None
    assert set(loaded) == TICKET_FIELDS
    assert loaded["customer_id"] == "C-101"
    assert loaded["summary"] == "Customer asked for a person"
    assert loaded["status"] == "open"

    second = reopened.create(
        customer_id="C-102",
        reason="not_found",
        summary="Help center had no answer",
    )
    assert second["ticket_id"] == "T-0002"
    assert second["existing"] is False
    assert TicketDesk(db_path=db_path).get("T-0002") is not None

    memory_desk = TicketDesk(":memory:")
    memory_desk.create(customer_id="C-103", reason="not_found", summary="Memory only")
    assert memory_desk.get("T-0001") is not None
    assert len(list(tmp_path.glob("**/*.db"))) == 1


def test_T1_store_db_persists_refunds_enforces_R13_and_continues_numbering(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "db" / "store.db"
    store = Store(today=TODAY, db_path=db_path)
    first = store.issue_refund("QB-1001", "F-102", "damaged")
    assert first == {"ok": True, "refund_id": "RF-0001", "amount": 520}

    reopened = Store(today=TODAY, db_path=db_path)
    assert reopened.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "F-102",
            "reason": "damaged",
            "amount": 520,
        }
    ]
    check = reopened.check_refund("QB-1001", "F-102", "damaged")
    assert check["eligible"] is False
    assert check["message"] == "This item has already been refunded."
    duplicate = reopened.issue_refund("QB-1001", "F-102", "damaged")
    assert duplicate == {"ok": False, "error": "This item has already been refunded."}
    assert len(reopened.list_refunds()) == 1

    second = reopened.issue_refund("QB-1001", "G-201", "damaged")
    assert second == {"ok": True, "refund_id": "RF-0002", "amount": 2350}
    third_store = Store(today=TODAY, db_path=db_path)
    assert [item["refund_id"] for item in third_store.list_refunds()] == [
        "RF-0001",
        "RF-0002",
    ]


def test_X3_store_db_persists_phase1_tickets_and_memory_mode_is_unchanged(
    tmp_path: Path,
) -> None:
    memory_store = Store(today=TODAY)
    assert memory_store.create_ticket("Order late", "delivery_problem", "high", "QB-1001") == {
        "ok": True,
        "ticket_id": "T-0001",
    }
    assert memory_store.issue_refund("QB-1001", "F-102", "damaged")["refund_id"] == "RF-0001"
    assert len(memory_store.list_tickets()) == 1
    assert len(memory_store.list_refunds()) == 1

    db_path = tmp_path / "phase1.db"
    store = Store(today=TODAY, db_path=db_path)
    created = store.create_ticket("Order late", "delivery_problem", "high", "QB-1001")
    assert created == {"ok": True, "ticket_id": "T-0001"}
    reopened = Store(today=TODAY, db_path=db_path)
    assert reopened.list_tickets() == [
        {
            "ticket_id": "T-0001",
            "summary": "Order late",
            "category": "delivery_problem",
            "priority": "high",
            "order_id": "QB-1001",
        }
    ]
    assert reopened.create_ticket("Wrong item", "refund", "normal")["ticket_id"] == "T-0002"


# ---------------------------------------------------------------------------
# T2 / T3 / T4 / T5 / T7 / T10: ticket fields, status moves, handover, reuse
# ---------------------------------------------------------------------------


def test_T2_ticket_has_full_fields_masks_pii_and_stores_refund_details() -> None:
    desk = TicketDesk(":memory:")
    raw_chat = ("Call 0300-1234567 or ayesha@example.com. " + "x" * 600).strip()
    result = desk.create(
        customer_id="C-101",
        reason="asked_for_human",
        summary="Call 0300-1234567 or ayesha@example.com",
        chat_summary=raw_chat,
    )
    assert result["ok"] is True
    ticket = desk.get("T-0001")
    assert ticket is not None
    assert set(ticket) == TICKET_FIELDS
    assert ticket["summary"] == "Call [PHONE] or [EMAIL]"
    assert "0300-1234567" not in ticket["summary"]
    assert "ayesha@example.com" not in ticket["summary"]
    assert len(ticket["chat_summary"]) <= 500
    assert "0300-1234567" not in ticket["chat_summary"]
    assert "ayesha@example.com" not in ticket["chat_summary"]
    assert ticket["created_at"] and ticket["updated_at"]
    assert ticket["staff_reply"] == ""
    assert ticket["internal_note"] == ""
    assert ticket["refund"] is None

    refund_ticket = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund review for G-201 on QB-1001 (Rs 2350)",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )
    stored = desk.get(refund_ticket["ticket_id"])
    assert stored is not None
    assert stored["refund"] == {
        "sku": "G-201",
        "amount": 2350,
        "refund_reason": "damaged",
    }
    assert stored["order_id"] == "QB-1001"
    assert stored["category"] == "refund"
    assert stored["priority"] == "high"

    # Validation and boundary checks.
    assert desk.create(customer_id="C-102", reason="not_found", summary="")["ok"] is False
    assert (
        desk.create(customer_id="C-102", reason="not_found", summary="x" * 201)["ok"]
        is False
    )
    assert (
        desk.create(customer_id="C-102", reason="not_found", summary="x" * 200)["ok"]
        is True
    )
    assert (
        desk.create(customer_id="C-102", reason="bad_reason", summary="Help")["ok"]
        is False
    )
    assert (
        desk.create(
            customer_id="C-102", reason="not_found", summary="Help", priority="bad"
        )["ok"]
        is False
    )
    assert (
        desk.create(
            customer_id="C-102", reason="not_found", summary="Help", category="bad"
        )["ok"]
        is False
    )
    assert (
        desk.create(
            customer_id="C-102", reason="not_found", summary="Help", order_id="bad"
        )["ok"]
        is False
    )
    assert (
        desk.create(
            customer_id="C-102", reason="not_found", summary="Help", refund="bad"
        )["ok"]
        is False
    )


def _prepare_status(desk: TicketDesk, customer_id: str, status: str) -> str:
    created = desk.create(
        customer_id=customer_id,
        reason="not_found",
        summary=f"Ticket prepared for {status}",
    )
    ticket_id = str(created["ticket_id"])
    if status == "in_progress":
        assert desk.set_status(ticket_id, "in_progress") == {"ok": True}
    elif status == "waiting_on_customer":
        assert desk.set_status(ticket_id, "waiting_on_customer") == {"ok": True}
    elif status == "resolved":
        assert desk.set_status(ticket_id, "resolved") == {"ok": True}
    elif status == "closed":
        assert desk.set_status(ticket_id, "resolved") == {"ok": True}
        assert desk.set_status(ticket_id, "closed") == {"ok": True}
    return ticket_id


def test_T3_allowed_and_disallowed_status_moves_persist(tmp_path: Path) -> None:
    db_path = tmp_path / "status.db"
    desk = TicketDesk(db_path=db_path)
    customer_number = 0

    for current in sorted(STATUSES):
        for target in sorted(STATUSES):
            customer_number += 1
            ticket_id = _prepare_status(desk, f"C-{customer_number:03d}", current)
            before = desk.get(ticket_id)
            assert before is not None and before["status"] == current
            result = desk.set_status(ticket_id, target)
            if target in MOVES[current]:
                assert result == {"ok": True}
                reloaded = TicketDesk(db_path=db_path).get(ticket_id)
                assert reloaded is not None and reloaded["status"] == target
            else:
                assert result == {
                    "ok": False,
                    "error": f"Cannot change status from {current} to {target}.",
                }
                reloaded = TicketDesk(db_path=db_path).get(ticket_id)
                assert reloaded is not None and reloaded["status"] == current

    assert desk.set_status("T-9999", "resolved") == {
        "ok": False,
        "error": "Ticket not found.",
    }
    assert desk.set_status("T-0001", "not_a_status") == {
        "ok": False,
        "error": "Invalid ticket status.",
    }


def test_T4_T5_reasons_and_handover_order_and_phrases() -> None:
    assert REASONS == {
        "not_found": "normal",
        "asked_for_human": "normal",
        "refund_review": "high",
        "safety": "urgent",
        "legal": "high",
        "chat_flagged": "high",
        "tool_error": "normal",
    }
    assert detect_handover("Smoke from the charger, I want a manager") == "safety"
    assert detect_handover("I will post on Facebook and call my lawyer") == "legal"
    assert detect_handover("Please connect me to a HUMAN") == "asked_for_human"
    assert detect_handover("Mujhe   AGENT   se   baat karni hai") == "asked_for_human"
    assert detect_handover("Banday se baat karwa dein") == "asked_for_human"
    assert detect_handover("How much is the delivery fee?") is None
    assert detect_handover("humanity is important") is None
    assert detect_handover("") is None


def test_T7_reuse_adds_note_persists_and_isolates_customer_and_closed_ticket(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "reuse.db"
    desk = TicketDesk(db_path=db_path)
    first = desk.create(
        customer_id="C-101",
        reason="asked_for_human",
        summary="Customer asked for a person",
    )
    assert first["ticket_id"] == "T-0001"
    assert first["existing"] is False

    second = desk.create(
        customer_id="C-101",
        reason="asked_for_human",
        summary="Customer asked for a person again",
    )
    assert second == {
        "ok": True,
        "ticket_id": "T-0001",
        "status": "open",
        "existing": True,
    }
    reopened = TicketDesk(db_path=db_path)
    ticket = reopened.get("T-0001")
    assert ticket is not None
    assert "same issue" in ticket["internal_note"].lower()
    assert "again" not in ticket["summary"].lower()

    # Different customer and different reason (without an order) get new tickets.
    assert (
        desk.create(
            customer_id="C-102",
            reason="asked_for_human",
            summary="Other customer asked for a person",
        )["ticket_id"]
        == "T-0002"
    )
    assert (
        desk.create(
            customer_id="C-101",
            reason="not_found",
            summary="Help center had no answer",
        )["ticket_id"]
        == "T-0003"
    )

    # Same order reuses the open ticket and keeps its original priority/status.
    ordered = desk.create(
        customer_id="C-103",
        reason="not_found",
        summary="Order question",
        order_id="QB-1002",
    )
    assert ordered["ticket_id"] == "T-0004"
    related = desk.create(
        customer_id="C-103",
        reason="legal",
        summary="Same order legal complaint",
        order_id="QB-1002",
    )
    assert related == {
        "ok": True,
        "ticket_id": "T-0004",
        "status": "open",
        "existing": True,
    }
    kept = TicketDesk(db_path=db_path).get("T-0004")
    assert kept is not None
    assert kept["priority"] == "normal"
    assert kept["reason"] == "not_found"
    assert kept["internal_note"]

    # A resolved/closed ticket does not block a new ticket for the same order.
    assert desk.set_status("T-0004", "resolved") == {"ok": True}
    fresh = desk.create(
        customer_id="C-103",
        reason="not_found",
        summary="New question after resolution",
        order_id="QB-1002",
    )
    assert fresh["ticket_id"] == "T-0005"
    assert fresh["existing"] is False


def test_T10_for_customer_returns_only_own_five_safe_fields(tmp_path: Path) -> None:
    desk = TicketDesk(db_path=tmp_path / "customers.db")
    desk.create(
        customer_id="C-101",
        reason="asked_for_human",
        summary="Ayesha needs help",
        chat_summary="Private chat summary for C-101",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )
    desk.add_note("T-0001", "Internal note never shown to customer")
    desk.create(customer_id="C-102", reason="not_found", summary="Bilal private ticket")
    desk.reply("T-0001", "Our team will help you.")

    listed = TicketDesk(db_path=tmp_path / "customers.db").for_customer("C-101")
    assert len(listed) == 1
    assert set(listed[0]) == {"ticket_id", "status", "summary", "order_id", "staff_reply"}
    assert listed[0]["staff_reply"] == "Our team will help you."
    assert "Internal note" not in str(listed)
    assert "Private chat summary" not in str(listed)
    assert "refund" not in str(listed).lower()
    assert "Bilal" not in str(listed)
    assert desk.for_customer("C-999") == []


# ---------------------------------------------------------------------------
# T6: triage for every new ticket
# ---------------------------------------------------------------------------


def test_T6_triage_sets_category_summary_order_and_keeps_higher_priority() -> None:
    model = FakeChatModel(
        structured_outputs=[
            _triage(
                category="order_status",
                priority="low",
                order_id="QB-1008",
                summary="Customer asks where order QB-1008 is.",
            )
        ]
    )
    desk = TicketDesk(":memory:", model=model)
    result = desk.create(
        customer_id="C-108",
        reason="not_found",
        summary="Original summary",
        category="other",
        chat_summary="Where is my order QB-1008?",
    )
    assert result["ok"] is True
    ticket = desk.get("T-0001")
    assert ticket is not None
    assert ticket["category"] == "order_status"
    assert ticket["summary"] == "Customer asks where order QB-1008 is."
    assert ticket["order_id"] == "QB-1008"
    # T4 default normal is higher than triage low.
    assert ticket["priority"] == "normal"

    high_model = FakeChatModel(
        structured_outputs=[
            _triage(
                category="complaint",
                priority="urgent",
                order_id="QB-1008",
                summary="Urgent complaint about order.",
                needs_human=True,
            )
        ]
    )
    raised = desk.create(
        customer_id="C-109",
        reason="not_found",
        summary="A late order complaint",
        chat_summary="I am very upset about my order QB-1008.",
        model=high_model,
    )
    assert raised["ok"] is True
    raised_ticket = desk.get(raised["ticket_id"])
    assert raised_ticket is not None
    assert raised_ticket["category"] == "complaint"
    assert raised_ticket["priority"] == "urgent"
    assert raised_ticket["summary"] == "Urgent complaint about order."
    assert raised_ticket["order_id"] == "QB-1008"


def test_T6_triage_failure_or_missing_model_falls_back_to_defaults() -> None:
    fallback_model = FakeChatModel(structured_outputs=[])
    desk = TicketDesk(":memory:", model=fallback_model)
    result = desk.create(
        customer_id="C-101",
        reason="legal",
        summary="Customer will call a lawyer",
        category="complaint",
        order_id="QB-1001",
        chat_summary="I will call my lawyer about QB-1001.",
    )
    ticket = desk.get(result["ticket_id"])
    assert ticket is not None
    assert ticket["category"] == "complaint"
    assert ticket["priority"] == "high"
    assert ticket["summary"] == "Customer will call a lawyer"
    assert ticket["order_id"] == "QB-1001"

    no_model_desk = TicketDesk(":memory:")
    created = no_model_desk.create(
        customer_id="C-102",
        reason="safety",
        summary="Smoke from charger",
        order_id=None,
        chat_summary="There was smoke from the charger.",
    )
    stored = no_model_desk.get(created["ticket_id"])
    assert stored is not None
    assert stored["category"] == "other"
    assert stored["priority"] == "urgent"
    assert stored["summary"] == "Smoke from charger"
    assert stored["order_id"] is None


def test_T6_duplicate_reuse_does_not_consume_triage_output() -> None:
    model = FakeChatModel(
        structured_outputs=[
            _triage(
                category="delivery_problem",
                priority="high",
                order_id=None,
                summary="First triaged ticket",
            ),
            _triage(
                category="refund",
                priority="normal",
                order_id=None,
                summary="Second triaged ticket",
            ),
        ]
    )
    desk = TicketDesk(":memory:", model=model)
    first = desk.create(
        customer_id="C-101",
        reason="not_found",
        summary="First issue",
        chat_summary="My delivery is late.",
    )
    assert first["ok"] is True
    duplicate = desk.create(
        customer_id="C-101",
        reason="not_found",
        summary="Same issue again",
        chat_summary="My delivery is still late.",
    )
    assert duplicate == {
        "ok": True,
        "ticket_id": "T-0001",
        "status": "open",
        "existing": True,
    }
    # A different customer's ticket consumes the second scripted triage output.
    second = desk.create(
        customer_id="C-102",
        reason="not_found",
        summary="Second customer issue",
        chat_summary="I need a refund.",
    )
    first_ticket = desk.get(first["ticket_id"])
    second_ticket = desk.get(second["ticket_id"])
    assert first_ticket is not None and first_ticket["summary"] == "First triaged ticket"
    assert second_ticket is not None and second_ticket["summary"] == "Second triaged ticket"


# ---------------------------------------------------------------------------
# T11: staff desk, ordering, reply/note, approve/reject, CLI and logs
# ---------------------------------------------------------------------------


def test_T11_open_tickets_priority_then_oldest_and_excludes_resolved_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stamps = iter(
        [
            "2026-12-23T10:00:00",
            "2026-12-23T10:05:00",
            "2026-12-23T10:10:00",
            "2026-12-23T09:00:00",
            "2026-12-23T08:00:00",
        ]
    )

    def fake_now() -> str:
        try:
            return next(stamps)
        except StopIteration:
            return "2026-12-23T11:00:00"

    monkeypatch.setattr(tickets_module, "_now_iso", fake_now)
    desk = TicketDesk(":memory:")
    t1 = desk.create(customer_id="C-101", reason="not_found", summary="Normal 10:00")
    t2 = desk.create(customer_id="C-102", reason="legal", summary="High 10:05")
    t3 = desk.create(customer_id="C-103", reason="safety", summary="Urgent 10:10")
    t4 = desk.create(customer_id="C-104", reason="legal", summary="High 09:00")
    t5 = desk.create(customer_id="C-105", reason="not_found", summary="Normal 08:00")
    assert [t1["ticket_id"], t2["ticket_id"], t3["ticket_id"]] == [
        "T-0001",
        "T-0002",
        "T-0003",
    ]
    assert [t4["ticket_id"], t5["ticket_id"]] == ["T-0004", "T-0005"]
    assert desk.set_status("T-0002", "resolved") == {"ok": True}

    ordered = [ticket["ticket_id"] for ticket in desk.open_tickets()]
    assert ordered == ["T-0003", "T-0004", "T-0005", "T-0001"]

    assert desk.set_status("T-0004", "resolved") == {"ok": True}
    assert desk.set_status("T-0004", "closed") == {"ok": True}
    assert desk.set_status("T-0001", "resolved") == {"ok": True}
    assert [ticket["ticket_id"] for ticket in desk.open_tickets()] == [
        "T-0003",
        "T-0005",
    ]


def test_T11_reply_and_note_mask_pii_and_persist(tmp_path: Path) -> None:
    db_path = tmp_path / "reply.db"
    desk = TicketDesk(db_path=db_path)
    desk.create(customer_id="C-101", reason="asked_for_human", summary="Need a person")

    assert desk.reply("T-0001", "Call 0300-1234567 or staff@example.com") == {"ok": True}
    assert desk.add_note("T-0001", "CNIC 42101-1234567-1 verified") == {"ok": True}
    assert desk.add_note("T-0001", "Second note") == {"ok": True}

    reopened = TicketDesk(db_path=db_path)
    ticket = reopened.get("T-0001")
    assert ticket is not None
    assert ticket["status"] == "waiting_on_customer"
    assert ticket["staff_reply"] == "Call [PHONE] or [EMAIL]"
    assert "0300-1234567" not in ticket["staff_reply"]
    assert "staff@example.com" not in ticket["staff_reply"]
    assert "42101-1234567-1" not in ticket["internal_note"]
    assert "[CNIC]" in ticket["internal_note"]
    assert "Second note" in ticket["internal_note"]

    assert desk.reply("T-9999", "Hello") == {"ok": False, "error": "Ticket not found."}
    assert desk.reply("T-0001", "   ") == {"ok": False, "error": "Reply is required."}
    assert desk.add_note("T-9999", "Hello") == {"ok": False, "error": "Ticket not found."}
    assert desk.add_note("T-0001", "   ") == {"ok": False, "error": "Note is required."}


def test_T11_approve_refund_ticket_pays_resolves_and_persists(tmp_path: Path) -> None:
    db_path = tmp_path / "approve.db"
    desk = TicketDesk(db_path=db_path)
    store = Store(today=TODAY, db_path=db_path)
    created = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund review for G-201 on QB-1001 (Rs 2350)",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )
    assert created["ticket_id"] == "T-0001"
    assert store.list_refunds() == []

    result = approve_refund_ticket(desk, store, "T-0001")
    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 2350}
    resolved = TicketDesk(db_path=db_path).get("T-0001")
    assert resolved is not None and resolved["status"] == "resolved"
    reopened_store = Store(today=TODAY, db_path=db_path)
    assert reopened_store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "G-201",
            "reason": "damaged",
            "amount": 2350,
        }
    ]
    # R13: the same item can never be paid again.
    assert reopened_store.issue_refund("QB-1001", "G-201", "damaged") == {
        "ok": False,
        "error": "This item has already been refunded.",
    }
    again = approve_refund_ticket(desk, store, "T-0001")
    assert again["ok"] is False
    assert "already resolved" in again["error"]
    assert len(store.list_refunds()) == 1


def test_T11_approve_refund_ticket_rechecks_rules_and_pays_nothing_when_ineligible(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "ineligible.db"
    desk = TicketDesk(db_path=db_path)
    store = Store(today=TODAY, db_path=db_path)

    assert approve_refund_ticket(desk, store, "T-9999") == {
        "ok": False,
        "error": "Ticket not found.",
    }

    non_refund = desk.create(
        customer_id="C-101", reason="asked_for_human", summary="Need a person"
    )
    result = approve_refund_ticket(desk, store, non_refund["ticket_id"])
    assert result == {"ok": False, "error": "This is not a refund ticket."}
    assert store.list_refunds() == []

    missing_details = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund review without details",
        category="refund",
        order_id="QB-1001",
    )
    result = approve_refund_ticket(desk, store, missing_details["ticket_id"])
    assert result == {"ok": False, "error": "Refund details are missing."}
    assert store.list_refunds() == []

    outside = desk.create(
        customer_id="C-102",
        reason="refund_review",
        summary="Refund review for F-104 on QB-1002",
        category="refund",
        order_id="QB-1002",
        refund={"sku": "F-104", "amount": 320, "refund_reason": "damaged"},
    )
    result = approve_refund_ticket(desk, store, outside["ticket_id"])
    assert result == {
        "ok": False,
        "error": "This item is outside the 1-day refund window.",
    }
    still_open = TicketDesk(db_path=db_path).get(outside["ticket_id"])
    assert still_open is not None and still_open["status"] == "open"
    assert store.list_refunds() == []

    # Already refunded before the ticket is approved.
    assert store.issue_refund("QB-1001", "F-102", "damaged")["ok"] is True
    already = desk.create(
        customer_id="C-103",
        reason="refund_review",
        summary="Refund review for F-102 on QB-1001",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    result = approve_refund_ticket(desk, store, already["ticket_id"])
    assert result == {"ok": False, "error": "This item has already been refunded."}
    assert len(store.list_refunds()) == 1
    still_open = TicketDesk(db_path=db_path).get(already["ticket_id"])
    assert still_open is not None and still_open["status"] == "open"


def test_T11_reject_refund_ticket_saves_masked_reason_resolves_and_validates(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "reject.db"
    desk = TicketDesk(db_path=db_path)
    store = Store(today=TODAY, db_path=db_path)
    refund_ticket = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund review for G-201 on QB-1001",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )
    ticket_id = refund_ticket["ticket_id"]
    assert reject_refund_ticket(desk, "T-9999", "Nope") == {
        "ok": False,
        "error": "Ticket not found.",
    }
    assert reject_refund_ticket(desk, ticket_id, "   ") == {
        "ok": False,
        "error": "Rejection reason is required.",
    }
    assert TicketDesk(db_path=db_path).get(ticket_id)["status"] == "open"  # type: ignore[index]

    result = reject_refund_ticket(
        desk, ticket_id, "Not covered. Call 0300-1234567 or email staff@example.com"
    )
    assert result == {"ok": True}
    reopened = TicketDesk(db_path=db_path)
    ticket = reopened.get(ticket_id)
    assert ticket is not None
    assert ticket["status"] == "resolved"
    assert "0300-1234567" not in ticket["staff_reply"]
    assert "staff@example.com" not in ticket["staff_reply"]
    assert "[PHONE]" in ticket["staff_reply"]
    assert "[EMAIL]" in ticket["staff_reply"]
    assert store.list_refunds() == []

    assert reject_refund_ticket(desk, ticket_id, "Again")["ok"] is False
    non_refund = desk.create(
        customer_id="C-102", reason="not_found", summary="Help center had no answer"
    )
    assert reject_refund_ticket(desk, non_refund["ticket_id"], "Reason") == {
        "ok": False,
        "error": "This is not a refund ticket.",
    }


def test_T11_cli_staff_tickets_and_ticket_show_details_in_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "cli_show.db"
    log_path = tmp_path / "cli_show.jsonl"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("STORE_TODAY", TODAY)
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", str(log_path))

    empty_code = cli.main(["staff", "tickets"])
    assert empty_code == 0
    assert "No open tickets." in capsys.readouterr().out

    desk = TicketDesk(db_path=db_path)
    desk.create(customer_id="C-101", reason="safety", summary="Smoke in parcel")
    desk.create(customer_id="C-102", reason="asked_for_human", summary="Needs a person")
    desk.create(customer_id="C-103", reason="legal", summary="Threatened legal action")
    desk.add_note("T-0002", "Internal note secret")
    desk.reply("T-0002", "We are checking your issue.")
    desk.create(
        customer_id="C-104",
        reason="refund_review",
        summary="Refund review for G-201 on QB-1001",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )

    code = cli.main(["staff", "tickets"])
    assert code == 0
    output = capsys.readouterr().out
    lines = [line for line in output.splitlines() if line.strip()]
    assert len(lines) == 4
    assert lines[0].startswith("T-0001 | urgent | open | C-101 | safety")
    assert lines[-1].startswith("T-0002 | normal | waiting_on_customer | C-102")
    assert output.index("T-0003") < output.index("T-0002")

    code = cli.main(["staff", "ticket", "T-0002"])
    assert code == 0
    details = capsys.readouterr().out
    assert "Ticket: T-0002" in details
    assert "Customer: C-102" in details
    assert "Status: waiting_on_customer" in details
    assert "Priority: normal" in details
    assert "Category: other" in details
    assert "Reason: asked_for_human" in details
    assert "Summary: Needs a person" in details
    assert "Staff reply: We are checking your issue." in details
    assert "Internal note: Internal note secret" in details

    code = cli.main(["staff", "ticket", "T-0004"])
    assert code == 0
    refund_details = capsys.readouterr().out
    assert "Refund SKU: G-201" in refund_details
    assert "Refund amount: Rs 2350" in refund_details
    assert "Refund reason: damaged" in refund_details

    code = cli.main(["staff", "ticket", "T-9999"])
    assert code == 1
    assert "Error: Ticket not found." in capsys.readouterr().out


def test_T11_cli_staff_reply_and_status_log_ticket_updated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "cli_update.db"
    log_path = tmp_path / "cli_update.jsonl"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("STORE_TODAY", TODAY)
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", str(log_path))
    desk = TicketDesk(db_path=db_path)
    desk.create(customer_id="C-101", reason="asked_for_human", summary="Needs a person")

    code = cli.main(["staff", "reply", "T-0001", "Your rider is on the way"])
    assert code == 0
    output = capsys.readouterr().out
    assert "T-0001" in output and "waiting_on_customer" in output
    reloaded = TicketDesk(db_path=db_path).get("T-0001")
    assert reloaded is not None
    assert reloaded["staff_reply"] == "Your rider is on the way"
    assert reloaded["status"] == "waiting_on_customer"

    code = cli.main(["staff", "status", "T-0001", "in_progress"])
    assert code == 0
    assert "in_progress" in capsys.readouterr().out
    assert TicketDesk(db_path=db_path).get("T-0001")["status"] == "in_progress"  # type: ignore[index]

    code = cli.main(["staff", "status", "T-0001", "open"])
    assert code == 1
    assert "Cannot change status from in_progress to open." in capsys.readouterr().out
    assert TicketDesk(db_path=db_path).get("T-0001")["status"] == "in_progress"  # type: ignore[index]

    code = cli.main(["staff", "status", "T-0001", "bogus"])
    assert code == 1
    assert "Invalid ticket status." in capsys.readouterr().out

    code = cli.main(["staff", "reply", "T-9999", "Hello"])
    assert code == 1
    assert "Error: Ticket not found." in capsys.readouterr().out

    events = read_log_events(log_path)
    updates = [event for event in events if event["event"] == "ticket_updated"]
    assert len(updates) == 2
    assert updates[0]["level"] == "INFO"
    assert updates[0]["ticket_id"] == "T-0001"
    assert updates[0]["status"] == "waiting_on_customer"
    assert updates[0]["customer_id"] == "C-101"
    assert updates[1]["status"] == "in_progress"
    raw_log = log_path.read_text(encoding="utf-8")
    assert "Your rider is on the way" not in raw_log


def test_T11_cli_staff_approve_and_reject_refund_ticket_log_and_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "cli_refunds.db"
    log_path = tmp_path / "cli_refunds.jsonl"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("STORE_TODAY", TODAY)
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", str(log_path))
    desk = TicketDesk(db_path=db_path)

    desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund review for G-201 on QB-1001",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )
    code = cli.main(["staff", "approve", "T-0001"])
    assert code == 0
    output = capsys.readouterr().out
    assert "RF-0001" in output and "2350" in output and "resolved" in output
    approved = TicketDesk(db_path=db_path).get("T-0001")
    assert approved is not None and approved["status"] == "resolved"
    assert Store(today=TODAY, db_path=db_path).list_refunds()[0]["refund_id"] == "RF-0001"

    desk.create(
        customer_id="C-102",
        reason="refund_review",
        summary="Refund review for G-203 on QB-1002",
        category="refund",
        order_id="QB-1002",
        refund={"sku": "G-203", "amount": 1020, "refund_reason": "damaged"},
    )
    code = cli.main(["staff", "reject", "T-0002", "Not eligible 0300-1234567"])
    assert code == 0
    assert "T-0002" in capsys.readouterr().out
    rejected = TicketDesk(db_path=db_path).get("T-0002")
    assert rejected is not None
    assert rejected["status"] == "resolved"
    assert "[PHONE]" in rejected["staff_reply"]
    assert "0300-1234567" not in rejected["staff_reply"]
    assert len(Store(today=TODAY, db_path=db_path).list_refunds()) == 1

    desk.create(
        customer_id="C-102",
        reason="refund_review",
        summary="Refund review for F-104 on QB-1002",
        category="refund",
        order_id="QB-1002",
        refund={"sku": "F-104", "amount": 320, "refund_reason": "damaged"},
    )
    code = cli.main(["staff", "approve", "T-0003"])
    assert code == 1
    assert "outside the 1-day refund window" in capsys.readouterr().out
    still_open = TicketDesk(db_path=db_path).get("T-0003")
    assert still_open is not None and still_open["status"] == "open"
    assert len(Store(today=TODAY, db_path=db_path).list_refunds()) == 1

    code = cli.main(["staff", "approve", "T-9999"])
    assert code == 1
    assert "Error: Ticket not found." in capsys.readouterr().out

    events = read_log_events(log_path)
    updates = [event for event in events if event["event"] == "ticket_updated"]
    assert [(event["ticket_id"], event["status"]) for event in updates] == [
        ("T-0001", "resolved"),
        ("T-0002", "resolved"),
    ]
    paid = [event for event in events if event["event"] == "refund_paid"]
    assert len(paid) == 1
    assert paid[0]["level"] == "INFO"
    assert paid[0]["refund_id"] == "RF-0001"
    assert paid[0]["amount"] == 2350
    assert paid[0]["ticket_id"] == "T-0001"
    assert paid[0]["customer_id"] == "C-101"
    raw_log = log_path.read_text(encoding="utf-8")
    assert "0300-1234567" not in raw_log
