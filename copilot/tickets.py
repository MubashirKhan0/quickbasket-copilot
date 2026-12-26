from __future__ import annotations

import copy
import json
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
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
    triage_message,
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


def _ticket_number(ticket_id: str) -> int:
    match = re.fullmatch(r"T-(\d+)", str(ticket_id))
    return int(match.group(1)) if match is not None else 0


class TicketDesk:
    """SQLite-backed ticket desk for customer handovers and refund reviews."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        model: Any = None,
        triage_model: Any = None,
    ) -> None:
        raw_path = str(db_path).strip() if db_path is not None else ""
        self.db_path = raw_path or ":memory:"
        self.model = triage_model if triage_model is not None else model
        self._lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None

        if self.db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
        else:
            parent = Path(self.db_path).parent
            if str(parent) not in {"", "."}:
                parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @property
    def triage_model(self) -> Any:
        return self.model

    @triage_model.setter
    def triage_model(self, value: Any) -> None:
        self.model = value

    @contextmanager
    def _db_connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._memory_conn is not None:
                yield self._memory_conn
                self._memory_conn.commit()
                return
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _init_db(self) -> None:
        with self._db_connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    order_id TEXT,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    chat_summary TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    staff_reply TEXT NOT NULL,
                    internal_note TEXT NOT NULL,
                    refund_json TEXT
                );
                """
            )

    @staticmethod
    def _row_to_ticket(row: sqlite3.Row) -> dict[str, Any]:
        raw_refund = row["refund_json"]
        return {
            "ticket_id": str(row["ticket_id"]),
            "customer_id": str(row["customer_id"]),
            "order_id": row["order_id"],
            "category": str(row["category"]),
            "priority": str(row["priority"]),
            "status": str(row["status"]),
            "reason": str(row["reason"]),
            "summary": str(row["summary"]),
            "chat_summary": str(row["chat_summary"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "staff_reply": str(row["staff_reply"]),
            "internal_note": str(row["internal_note"]),
            "refund": json.loads(raw_refund) if raw_refund else None,
        }

    @staticmethod
    def _open_ticket(ticket: dict[str, Any]) -> bool:
        return ticket["status"] not in {"resolved", "closed"}

    def _find(self, ticket_id: str) -> dict[str, Any] | None:
        with self._db_connection() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE ticket_id = ?", (str(ticket_id),)
            ).fetchone()
        return self._row_to_ticket(row) if row is not None else None

    def _find_reusable(
        self,
        conn: sqlite3.Connection,
        customer_id: str,
        reason: str,
        order_id: str | None,
    ) -> dict[str, Any] | None:
        base_sql = (
            "SELECT * FROM tickets WHERE customer_id = ? "
            "AND status NOT IN ('resolved', 'closed')"
        )
        if order_id is not None:
            row = conn.execute(
                base_sql + " AND order_id = ? ORDER BY rowid LIMIT 1",
                (customer_id, order_id),
            ).fetchone()
        else:
            row = conn.execute(
                base_sql + " AND order_id IS NULL AND reason = ? ORDER BY rowid LIMIT 1",
                (customer_id, reason),
            ).fetchone()
        return self._row_to_ticket(row) if row is not None else None

    @staticmethod
    def _next_ticket_id(conn: sqlite3.Connection) -> str:
        rows = conn.execute("SELECT ticket_id FROM tickets").fetchall()
        highest = 0
        for row in rows:
            highest = max(highest, _ticket_number(str(row["ticket_id"])))
        return f"T-{highest + 1:04d}"

    def _apply_triage(
        self,
        *,
        model: Any,
        triage_text: str,
        category: str,
        priority: str,
        summary: str,
        order_id: str | None,
    ) -> tuple[str, str, str, str | None]:
        """Apply T6 triage on masked text; fall back to the supplied defaults."""
        if model is None:
            return category, priority, summary, order_id
        try:
            triaged = triage_message(triage_text, model)
        except Exception:
            return category, priority, summary, order_id
        if triaged is None:
            return category, priority, summary, order_id

        final_category = category
        final_priority = priority
        final_summary = summary
        final_order_id = order_id

        triage_category = getattr(triaged, "category", None)
        if triage_category in TICKET_CATEGORIES:
            final_category = str(triage_category)

        triage_priority = getattr(triaged, "priority", None)
        if triage_priority in PRIORITY_ORDER:
            final_priority = _higher_priority(final_priority, str(triage_priority))

        triage_summary = " ".join(str(getattr(triaged, "summary", "") or "").split())
        if triage_summary:
            masked = mask_pii(triage_summary)[:200].strip()
            if masked:
                final_summary = masked

        if final_order_id is None:
            triage_order = getattr(triaged, "order_id", None)
            if triage_order:
                normalized = normalize_order_id(str(triage_order))
                if normalized is not None:
                    final_order_id = normalized

        return final_category, final_priority, final_summary, final_order_id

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
        model: Any = None,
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

        # T7: reuse an open ticket before running triage (T6).
        with self._db_connection() as conn:
            existing = self._find_reusable(
                conn, customer_id, reason, linked_order_id
            )
            if existing is not None:
                note = f"Customer contacted again about the same issue ({reason})."
                internal_note = existing["internal_note"]
                if note not in internal_note:
                    internal_note = f"{internal_note}\n{note}".strip()
                conn.execute(
                    "UPDATE tickets SET internal_note = ?, updated_at = ? "
                    "WHERE ticket_id = ?",
                    (internal_note, now, existing["ticket_id"]),
                )
                return {
                    "ok": True,
                    "ticket_id": existing["ticket_id"],
                    "status": existing["status"],
                    "existing": True,
                }

        # T6: triage every new ticket on masked text; failures keep defaults.
        triage_model = model if model is not None else self.model
        triage_text = clean_chat_summary if clean_chat_summary else clean_summary
        (
            final_category,
            final_priority,
            final_summary,
            final_order_id,
        ) = self._apply_triage(
            model=triage_model,
            triage_text=triage_text,
            category=clean_category,
            priority=final_priority,
            summary=clean_summary,
            order_id=linked_order_id,
        )

        with self._db_connection() as conn:
            ticket_id = self._next_ticket_id(conn)
            conn.execute(
                "INSERT INTO tickets (ticket_id, customer_id, order_id, category, "
                "priority, status, reason, summary, chat_summary, created_at, "
                "updated_at, staff_reply, internal_note, refund_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ticket_id,
                    customer_id,
                    final_order_id,
                    final_category,
                    final_priority,
                    "open",
                    reason,
                    final_summary,
                    clean_chat_summary,
                    now,
                    now,
                    "",
                    "",
                    json.dumps(copy.deepcopy(refund), ensure_ascii=False)
                    if refund is not None
                    else None,
                ),
            )
        return {
            "ok": True,
            "ticket_id": ticket_id,
            "status": "open",
            "existing": False,
        }

    def get(self, ticket_id: str) -> dict[str, Any] | None:
        return self._find(str(ticket_id))

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        with self._db_connection() as conn:
            rows = conn.execute(
                "SELECT ticket_id, status, summary, order_id, staff_reply "
                "FROM tickets WHERE customer_id = ? ORDER BY rowid",
                (customer_id,),
            ).fetchall()
        return [
            {
                "ticket_id": str(row["ticket_id"]),
                "status": str(row["status"]),
                "summary": str(row["summary"]),
                "order_id": row["order_id"],
                "staff_reply": str(row["staff_reply"]),
            }
            for row in rows
        ]

    def open_tickets(self) -> list[dict[str, Any]]:
        with self._db_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM tickets WHERE status NOT IN ('resolved', 'closed')"
            ).fetchall()
        open_items = [self._row_to_ticket(row) for row in rows]
        open_items.sort(
            key=lambda ticket: (
                -PRIORITY_ORDER[ticket["priority"]],
                ticket["created_at"],
                _ticket_number(ticket["ticket_id"]),
            )
        )
        return open_items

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
        with self._db_connection() as conn:
            conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status, _now_iso(), ticket["ticket_id"]),
            )
        return {"ok": True}

    def reply(self, ticket_id: str, text: str) -> dict[str, Any]:
        ticket = self._find(str(ticket_id))
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "Reply is required."}
        with self._db_connection() as conn:
            conn.execute(
                "UPDATE tickets SET staff_reply = ?, status = ?, updated_at = ? "
                "WHERE ticket_id = ?",
                (
                    mask_pii(text.strip()),
                    "waiting_on_customer",
                    _now_iso(),
                    ticket["ticket_id"],
                ),
            )
        return {"ok": True}

    def add_note(self, ticket_id: str, text: str) -> dict[str, Any]:
        ticket = self._find(str(ticket_id))
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "Note is required."}
        note = mask_pii(text.strip())
        internal_note = f"{ticket['internal_note']}\n{note}".strip()
        with self._db_connection() as conn:
            conn.execute(
                "UPDATE tickets SET internal_note = ?, updated_at = ? "
                "WHERE ticket_id = ?",
                (internal_note, _now_iso(), ticket["ticket_id"]),
            )
        return {"ok": True}


def _is_refund_ticket(ticket: dict[str, Any]) -> bool:
    return ticket.get("reason") == "refund_review"


def approve_refund_ticket(
    desk: Any, store: Any, ticket_id: str
) -> dict[str, Any]:
    """Re-check every refund rule through the store, pay, and resolve the ticket."""
    ticket = desk.get(ticket_id)
    if not isinstance(ticket, dict):
        return {"ok": False, "error": "Ticket not found."}
    if not _is_refund_ticket(ticket):
        return {"ok": False, "error": "This is not a refund ticket."}
    status = str(ticket.get("status") or "")
    if status in {"resolved", "closed"}:
        return {"ok": False, "error": f"Ticket is already {status}."}

    refund = ticket.get("refund")
    order_id = ticket.get("order_id")
    if (
        not isinstance(refund, dict)
        or not isinstance(order_id, str)
        or not order_id.strip()
        or not isinstance(refund.get("sku"), str)
        or not str(refund.get("sku")).strip()
        or not isinstance(refund.get("refund_reason"), str)
        or not str(refund.get("refund_reason")).strip()
    ):
        return {"ok": False, "error": "Refund details are missing."}

    try:
        result = store.issue_refund(
            order_id,
            str(refund["sku"]),
            str(refund["refund_reason"]),
        )
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Refund could not be issued: {type(exc).__name__}",
        }
    if not isinstance(result, dict) or result.get("ok") is not True:
        error = (
            result.get("error")
            if isinstance(result, dict) and result.get("error")
            else "Refund is not eligible."
        )
        return {"ok": False, "error": str(error)}

    status_result = desk.set_status(ticket_id, "resolved")
    if not isinstance(status_result, dict) or status_result.get("ok") is not True:
        error = (
            status_result.get("error")
            if isinstance(status_result, dict) and status_result.get("error")
            else "Ticket could not be resolved."
        )
        return {"ok": False, "error": str(error)}
    return {
        "ok": True,
        "refund_id": str(result.get("refund_id") or ""),
        "amount": int(result.get("amount", 0)),
    }


def reject_refund_ticket(
    desk: Any, ticket_id: str, reason: str
) -> dict[str, Any]:
    """Save the masked rejection reason as the staff reply and resolve the ticket."""
    ticket = desk.get(ticket_id)
    if not isinstance(ticket, dict):
        return {"ok": False, "error": "Ticket not found."}
    if not _is_refund_ticket(ticket):
        return {"ok": False, "error": "This is not a refund ticket."}
    status = str(ticket.get("status") or "")
    if status in {"resolved", "closed"}:
        return {"ok": False, "error": f"Ticket is already {status}."}
    if not isinstance(reason, str) or not reason.strip():
        return {"ok": False, "error": "Rejection reason is required."}

    replied = desk.reply(ticket_id, reason.strip())
    if not isinstance(replied, dict) or replied.get("ok") is not True:
        error = (
            replied.get("error")
            if isinstance(replied, dict) and replied.get("error")
            else "Could not save the rejection reason."
        )
        return {"ok": False, "error": str(error)}
    status_result = desk.set_status(ticket_id, "resolved")
    if not isinstance(status_result, dict) or status_result.get("ok") is not True:
        error = (
            status_result.get("error")
            if isinstance(status_result, dict) and status_result.get("error")
            else "Ticket could not be resolved."
        )
        return {"ok": False, "error": str(error)}
    return {"ok": True}
