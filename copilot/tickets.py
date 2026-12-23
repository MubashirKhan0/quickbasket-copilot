from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any

from copilot.safety import mask_pii
from copilot.store import (
    TICKET_CATEGORIES,
    TICKET_PRIORITIES,
    normalize_order_id,
)
from copilot.triage import (
    LEGAL_PUBLIC_PATTERN,
    PRIORITY_ORDER,
    SAFETY_PATTERN,
)

REASONS: dict[str, str] = {
    "not_found": "normal",
    "asked_for_human": "normal",
    "refund_review": "high",
    "safety": "urgent",
    "legal": "high",
    "chat_flagged": "high",
    "tool_error": "normal",
}

STATUSES: set[str] = {
    "open",
    "in_progress",
    "waiting_on_customer",
    "resolved",
    "closed",
}

MOVES: dict[str, set[str]] = {
    "open": {"in_progress", "waiting_on_customer", "resolved"},
    "in_progress": {"waiting_on_customer", "resolved"},
    "waiting_on_customer": {"in_progress", "resolved"},
    "resolved": {"closed", "in_progress"},
    "closed": set(),
}

ASKED_FOR_HUMAN_PHRASES = (
    "human",
    "real person",
    "talk to someone",
    "talk to a person",
    "customer care",
    "manager",
    "agent se baat",
    "insaan se baat",
    "kisi se baat",
    "banday se baat",
)


def _phrase_pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    parts = [
        re.escape(phrase).replace(r"\ ", r"\s+")
        for phrase in sorted(phrases, key=len, reverse=True)
    ]
    expression = r"(?<![A-Za-z0-9_])(?:" + "|".join(parts) + r")(?![A-Za-z0-9_])"
    return re.compile(expression, re.IGNORECASE)


ASKED_FOR_HUMAN_PATTERN = _phrase_pattern(ASKED_FOR_HUMAN_PHRASES)


def detect_handover(text: str) -> str | None:
    """Return the handover reason for a customer message, or None (T4, T5)."""
    if not isinstance(text, str):
        return None
    if SAFETY_PATTERN.search(text):
        return "safety"
    if LEGAL_PUBLIC_PATTERN.search(text):
        return "legal"
    if ASKED_FOR_HUMAN_PATTERN.search(text):
        return "asked_for_human"
    return None


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _higher_priority(first: str, second: str) -> str:
    if PRIORITY_ORDER[first] >= PRIORITY_ORDER[second]:
        return first
    return second


class TicketDesk:
    """Minimal in-memory ticket desk core for Feature 5.

    Feature 6 extends this module with SQLite persistence, triage, full T1-T13
    rules, refund ticket approval/rejection and staff terminal commands.
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._tickets: list[dict[str, Any]] = []

    def _find(self, ticket_id: str) -> dict[str, Any] | None:
        for ticket in self._tickets:
            if ticket["ticket_id"] == ticket_id:
                return ticket
        return None

    @staticmethod
    def _open_ticket(ticket: dict[str, Any]) -> bool:
        return ticket["status"] not in {"resolved", "closed"}

    def create(
        self,
        customer_id: str,
        reason: str,
        summary: str,
        category: str = "other",
        priority: str | None = None,
        order_id: str | None = None,
        chat_summary: str = "",
        refund: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a ticket, or add a note and return the existing open ticket."""
        if not isinstance(reason, str) or reason not in REASONS:
            return {"ok": False, "error": "Invalid ticket reason."}

        if not isinstance(summary, str) or not summary.strip():
            return {"ok": False, "error": "Summary is required."}
        clean_summary = mask_pii(summary.strip())
        if len(clean_summary) > 200:
            return {"ok": False, "error": "Summary must be at most 200 characters."}

        clean_category = category.strip() if isinstance(category, str) else ""
        if clean_category not in TICKET_CATEGORIES:
            return {"ok": False, "error": "Invalid ticket category."}

        if priority is None:
            final_priority = REASONS[reason]
        else:
            if not isinstance(priority, str) or priority.strip() not in TICKET_PRIORITIES:
                return {"ok": False, "error": "Invalid ticket priority."}
            final_priority = _higher_priority(priority.strip(), REASONS[reason])

        linked_order_id: str | None = None
        if order_id is not None and not (
            isinstance(order_id, str) and not order_id.strip()
        ):
            normalized = normalize_order_id(str(order_id))
            if normalized is None:
                return {"ok": False, "error": "Invalid order ID."}
            linked_order_id = normalized

        if refund is not None and not isinstance(refund, dict):
            return {"ok": False, "error": "Invalid refund details."}

        clean_chat_summary = mask_pii(str(chat_summary or ""))[:500]
        now = _now_iso()

        for existing in self._tickets:
            if existing["customer_id"] != customer_id:
                continue
            if not self._open_ticket(existing):
                continue
            if linked_order_id is not None:
                matches = existing["order_id"] == linked_order_id
            else:
                matches = (
                    existing["order_id"] is None and existing["reason"] == reason
                )
            if not matches:
                continue
            note = f"Customer contacted again about the same issue ({reason})."
            if note not in existing["internal_note"]:
                existing["internal_note"] = (
                    f"{existing['internal_note']}\n{note}".strip()
                )
            existing["updated_at"] = now
            return {
                "ok": True,
                "ticket_id": existing["ticket_id"],
                "status": existing["status"],
                "existing": True,
            }

        ticket_id = f"T-{len(self._tickets) + 1:04d}"
        ticket: dict[str, Any] = {
            "ticket_id": ticket_id,
            "customer_id": customer_id,
            "order_id": linked_order_id,
            "category": clean_category,
            "priority": final_priority,
            "status": "open",
            "reason": reason,
            "summary": clean_summary,
            "chat_summary": clean_chat_summary,
            "created_at": now,
            "updated_at": now,
            "staff_reply": "",
            "internal_note": "",
            "refund": copy.deepcopy(refund) if refund is not None else None,
        }
        self._tickets.append(ticket)
        return {
            "ok": True,
            "ticket_id": ticket_id,
            "status": "open",
            "existing": False,
        }

    def get(self, ticket_id: str) -> dict[str, Any] | None:
        ticket = self._find(str(ticket_id))
        if ticket is None:
            return None
        return copy.deepcopy(ticket)

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        fields = ("ticket_id", "status", "summary", "order_id", "staff_reply")
        return [
            {field: ticket[field] for field in fields}
            for ticket in self._tickets
            if ticket["customer_id"] == customer_id
        ]

    def open_tickets(self) -> list[dict[str, Any]]:
        open_items = [ticket for ticket in self._tickets if self._open_ticket(ticket)]
        open_items.sort(
            key=lambda ticket: (
                -PRIORITY_ORDER[ticket["priority"]],
                ticket["created_at"],
                ticket["ticket_id"],
            )
        )
        return [copy.deepcopy(ticket) for ticket in open_items]

    def set_status(self, ticket_id: str, status: str) -> dict[str, Any]:
        ticket = self._find(str(ticket_id))
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if not isinstance(status, str) or status not in STATUSES:
            return {"ok": False, "error": "Invalid ticket status."}
        current = ticket["status"]
        if status not in MOVES[current]:
            return {
                "ok": False,
                "error": f"Cannot change status from {current} to {status}.",
            }
        ticket["status"] = status
        ticket["updated_at"] = _now_iso()
        return {"ok": True}

    def reply(self, ticket_id: str, text: str) -> dict[str, Any]:
        ticket = self._find(str(ticket_id))
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "Reply is required."}
        ticket["staff_reply"] = mask_pii(text.strip())
        ticket["status"] = "waiting_on_customer"
        ticket["updated_at"] = _now_iso()
        return {"ok": True}

    def add_note(self, ticket_id: str, text: str) -> dict[str, Any]:
        ticket = self._find(str(ticket_id))
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "Note is required."}
        note = mask_pii(text.strip())
        ticket["internal_note"] = f"{ticket['internal_note']}\n{note}".strip()
        ticket["updated_at"] = _now_iso()
        return {"ok": True}
