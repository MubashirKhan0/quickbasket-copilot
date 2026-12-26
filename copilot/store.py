from __future__ import annotations

import copy
import json
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from copilot.config import store_today
from copilot.safety import mask_pii

ORDER_ID_PATTERN = re.compile(r"^#?\s*QB(?:\s*-\s*|\s*)?(\d{4})$", re.IGNORECASE)
TICKET_CATEGORIES = frozenset(
    {
        "order_status",
        "refund",
        "delivery_problem",
        "product_question",
        "complaint",
        "other",
    }
)
TICKET_PRIORITIES = frozenset({"low", "normal", "high", "urgent"})
REFUND_REASONS = frozenset(
    {"damaged", "wrong_item", "missing", "expired", "not_working", "changed_mind"}
)
REASON_CATEGORIES: dict[str, frozenset[str]] = {
    "damaged": frozenset({"fresh", "grocery", "household", "electronics"}),
    "wrong_item": frozenset({"fresh", "grocery", "household", "electronics"}),
    "missing": frozenset({"fresh", "grocery", "household", "electronics"}),
    "expired": frozenset({"fresh", "grocery"}),
    "not_working": frozenset({"electronics"}),
    "changed_mind": frozenset({"grocery", "household"}),
}


def normalize_order_id(text: str) -> str | None:
    """Turn accepted order ID spellings into QB-1001, or return None."""
    if not isinstance(text, str):
        return None

    match = ORDER_ID_PATTERN.match(text.strip())
    if match is None:
        return None
    return f"QB-{match.group(1)}"


def normalize_refund_reason(reason: Any) -> str | None:
    """Turn accepted reason spellings into the canonical reason, or return None."""
    if not isinstance(reason, str):
        return None

    normalized = re.sub(r"[\s-]+", "_", reason.strip().lower())
    if normalized not in REFUND_REASONS:
        return None
    return normalized


def _mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 6:
        return "[PHONE]"
    return f"{digits[:4]}-{'*' * (len(digits) - 6)}{digits[-2:]}"


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


class Store:
    """In-memory QuickBasket store with its own tickets and refunds."""

    def __init__(
        self,
        data_dir: str | Path = "data",
        today: str | None = None,
        db_path: str | Path | None = None,
    ) -> None:
        self._data_path = self._resolve_data_dir(data_dir)

        today_text = store_today() if today is None else today
        today_date = _parse_date(today_text)
        if today_date is None:
            raise ValueError(f"Invalid store date: {today_text!r}")
        self._today_date = today_date

        self._tickets: list[dict[str, Any]] = []
        self._refunds: list[dict[str, Any]] = []

        self._db_path: str | None = (
            str(db_path) if db_path is not None and str(db_path).strip() else None
        )
        self._lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None
        if self._db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
        elif self._db_path is not None:
            parent = Path(self._db_path).parent
            if str(parent) not in {"", "."}:
                parent.mkdir(parents=True, exist_ok=True)
        if self._db_path is not None:
            self._init_db()
            self._load_db_state()

        self._products = self._load_products()
        self._product_by_sku = {product["sku"].upper(): product for product in self._products}
        self._orders = self._load_orders()

    @contextmanager
    def _db_connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._memory_conn is not None:
                yield self._memory_conn
                self._memory_conn.commit()
                return
            assert self._db_path is not None
            conn = sqlite3.connect(self._db_path)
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
                CREATE TABLE IF NOT EXISTS refunds (
                    refund_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    amount INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS store_tickets (
                    ticket_id TEXT PRIMARY KEY,
                    summary TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    order_id TEXT
                );
                """
            )

    def _load_db_state(self) -> None:
        with self._db_connection() as conn:
            refund_rows = conn.execute(
                "SELECT refund_id, order_id, sku, reason, amount FROM refunds ORDER BY rowid"
            ).fetchall()
            ticket_rows = conn.execute(
                "SELECT ticket_id, summary, category, priority, order_id "
                "FROM store_tickets ORDER BY rowid"
            ).fetchall()
        self._refunds = [
            {
                "refund_id": str(row["refund_id"]),
                "order_id": str(row["order_id"]),
                "sku": str(row["sku"]),
                "reason": str(row["reason"]),
                "amount": int(row["amount"]),
            }
            for row in refund_rows
        ]
        self._tickets = [
            {
                "ticket_id": str(row["ticket_id"]),
                "summary": str(row["summary"]),
                "category": str(row["category"]),
                "priority": str(row["priority"]),
                "order_id": row["order_id"],
            }
            for row in ticket_rows
        ]

    @staticmethod
    def _resolve_data_dir(data_dir: str | Path) -> Path:
        path = Path(data_dir)
        if not path.is_dir() and str(data_dir) == "data":
            fallback = Path(__file__).resolve().parent.parent / "data"
            if fallback.is_dir():
                return fallback
        if not path.is_dir():
            raise FileNotFoundError(f"Data folder not found: {path}")
        return path

    def _load_products(self) -> list[dict[str, Any]]:
        products_path = self._data_path / "products.json"
        with products_path.open(encoding="utf-8") as handle:
            raw_products = json.load(handle)

        return [
            {
                "sku": str(product["sku"]),
                "name": str(product["name"]),
                "category": str(product["category"]),
                "price": int(product["price"]),
                "in_stock": bool(product["in_stock"]),
            }
            for product in raw_products
        ]

    def _load_orders(self) -> dict[str, dict[str, Any]]:
        orders_path = self._data_path / "orders.json"
        with orders_path.open(encoding="utf-8") as handle:
            raw_orders = json.load(handle)

        orders: dict[str, dict[str, Any]] = {}
        for raw_order in raw_orders:
            order = self._build_order(raw_order)
            orders[order["order_id"].upper()] = order
        return orders

    def _build_order(self, raw_order: dict[str, Any]) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        for raw_item in raw_order.get("items", []):
            raw_sku = str(raw_item["sku"])
            product = self._product_by_sku.get(raw_sku.upper())
            quantity = int(raw_item["qty"])
            price = int(raw_item["price"])
            items.append(
                {
                    "sku": product["sku"] if product else raw_sku,
                    "name": product["name"] if product else raw_sku,
                    "category": product["category"] if product else "unknown",
                    "qty": quantity,
                    "price": price,
                    "line_total": quantity * price,
                }
            )

        return {
            "order_id": str(raw_order["order_id"]),
            "customer_name": str(raw_order.get("customer_name", "")),
            "phone": _mask_phone(str(raw_order.get("phone", ""))),
            "area": str(raw_order.get("area", "")),
            "note": mask_pii(str(raw_order.get("note") or "")),
            "status": str(raw_order.get("status", "")),
            "placed_on": raw_order.get("placed_on"),
            "delivered_on": raw_order.get("delivered_on"),
            "items": items,
            "delivery_fee": int(raw_order.get("delivery_fee", 0)),
            "total": int(raw_order.get("total", 0)),
        }

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        normalized_id = normalize_order_id(order_id)
        if normalized_id is None:
            return None

        order = self._orders.get(normalized_id.upper())
        if order is None:
            return None
        return copy.deepcopy(order)

    def find_products(self, query: str) -> list[dict[str, Any]]:
        if not isinstance(query, str):
            return []

        needle = query.strip().lower()
        if not needle:
            return []

        results: list[dict[str, Any]] = []
        for product in self._products:
            if needle in product["name"].lower() or needle in product["sku"].lower():
                results.append(copy.deepcopy(product))
                if len(results) == 5:
                    break
        return results

    @staticmethod
    def _refund_refused(message: str) -> dict[str, Any]:
        return {"eligible": False, "amount": 0, "message": message}

    def check_refund(self, order_id: str, sku: str, reason: str) -> dict[str, Any]:
        normalized_id = normalize_order_id(order_id)
        if normalized_id is None or normalized_id.upper() not in self._orders:
            return self._refund_refused("Order not found.")

        order = self._orders[normalized_id.upper()]
        if order["status"] != "delivered":
            return self._refund_refused("Only delivered orders can be refunded.")

        delivered_on = _parse_date(order.get("delivered_on"))
        if delivered_on is None:
            return self._refund_refused("This order has no delivery date.")

        if not isinstance(sku, str) or not sku.strip():
            return self._refund_refused("Item is not in this order.")

        wanted_sku = sku.strip().upper()
        item = next(
            (line for line in order["items"] if line["sku"].upper() == wanted_sku),
            None,
        )
        if item is None:
            return self._refund_refused("Item is not in this order.")

        normalized_reason = normalize_refund_reason(reason)
        if normalized_reason is None:
            return self._refund_refused("This refund reason is not allowed.")

        allowed_categories = REASON_CATEGORIES[normalized_reason]
        if item["category"] not in allowed_categories:
            return self._refund_refused(
                "This refund reason is not allowed for this product category."
            )

        days_since_delivery = (self._today_date - delivered_on).days
        limit = 1 if item["category"] == "fresh" else 7
        if days_since_delivery < 0 or days_since_delivery > limit:
            return self._refund_refused(
                f"This item is outside the {limit}-day refund window."
            )

        already_refunded = any(
            refund["order_id"] == order["order_id"]
            and refund["sku"].upper() == item["sku"].upper()
            for refund in self._refunds
        )
        if already_refunded:
            return self._refund_refused("This item has already been refunded.")

        amount = item["qty"] * item["price"]
        return {
            "eligible": True,
            "amount": amount,
            "message": f"Eligible for a refund of Rs {amount}.",
        }

    def issue_refund(self, order_id: str, sku: str, reason: str) -> dict[str, Any]:
        check = self.check_refund(order_id, sku, reason)
        if not check["eligible"]:
            return {"ok": False, "error": check["message"]}

        normalized_id = normalize_order_id(order_id)
        if normalized_id is None:
            return {"ok": False, "error": "Order not found."}

        order = self._orders[normalized_id.upper()]
        wanted_sku = sku.strip().upper()
        item = next(
            line for line in order["items"] if line["sku"].upper() == wanted_sku
        )
        normalized_reason = normalize_refund_reason(reason)
        if normalized_reason is None:
            return {"ok": False, "error": "This refund reason is not allowed."}

        refund_id = f"RF-{self._next_refund_number():04d}"
        refund = {
            "refund_id": refund_id,
            "order_id": order["order_id"],
            "sku": item["sku"],
            "reason": normalized_reason,
            "amount": check["amount"],
        }
        if self._db_path is not None:
            with self._db_connection() as conn:
                conn.execute(
                    "INSERT INTO refunds (refund_id, order_id, sku, reason, amount) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        refund["refund_id"],
                        refund["order_id"],
                        refund["sku"],
                        refund["reason"],
                        refund["amount"],
                    ),
                )
        self._refunds.append(refund)
        return {"ok": True, "refund_id": refund_id, "amount": check["amount"]}

    def _next_refund_number(self) -> int:
        highest = 0
        for refund in self._refunds:
            match = re.fullmatch(r"RF-(\d+)", str(refund.get("refund_id", "")))
            if match is not None:
                highest = max(highest, int(match.group(1)))
        return highest + 1

    def list_refunds(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._refunds)

    def create_ticket(
        self,
        summary: str,
        category: str,
        priority: str,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(summary, str) or not summary.strip():
            return {"ok": False, "error": "Summary is required."}
        clean_summary = summary.strip()
        if len(clean_summary) > 200:
            return {"ok": False, "error": "Summary must be at most 200 characters."}

        if not isinstance(category, str) or category.strip() not in TICKET_CATEGORIES:
            return {"ok": False, "error": "Invalid ticket category."}

        if not isinstance(priority, str) or priority.strip() not in TICKET_PRIORITIES:
            return {"ok": False, "error": "Invalid ticket priority."}

        linked_order_id: str | None = None
        order_was_given = order_id is not None and not (
            isinstance(order_id, str) and not order_id.strip()
        )
        if order_was_given:
            normalized_id = normalize_order_id(order_id)
            if normalized_id is None:
                return {"ok": False, "error": "Invalid order ID."}
            if normalized_id.upper() not in self._orders:
                return {"ok": False, "error": "Order not found."}
            linked_order_id = normalized_id

        highest_ticket = 0
        for existing in self._tickets:
            match = re.fullmatch(r"T-(\d+)", str(existing.get("ticket_id", "")))
            if match is not None:
                highest_ticket = max(highest_ticket, int(match.group(1)))
        ticket_id = f"T-{highest_ticket + 1:04d}"
        ticket = {
            "ticket_id": ticket_id,
            "summary": clean_summary,
            "category": category.strip(),
            "priority": priority.strip(),
            "order_id": linked_order_id,
        }
        if self._db_path is not None:
            with self._db_connection() as conn:
                conn.execute(
                    "INSERT INTO store_tickets (ticket_id, summary, category, priority, order_id) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        ticket["ticket_id"],
                        ticket["summary"],
                        ticket["category"],
                        ticket["priority"],
                        ticket["order_id"],
                    ),
                )
        self._tickets.append(ticket)
        return {"ok": True, "ticket_id": ticket_id}

    def list_tickets(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._tickets)
