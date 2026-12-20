from pathlib import Path

import pytest

from copilot.safety import mask_pii
from copilot.store import Store, normalize_order_id

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
TODAY = "2026-12-21"


@pytest.fixture
def store() -> Store:
    return Store(data_dir=DATA_DIR, today=TODAY)


# ---------------------------------------------------------------------------
# R5: Personal data masking
# ---------------------------------------------------------------------------

def test_R5a_phone_is_masked() -> None:
    assert mask_pii("Call 0300-1234567") == "Call [PHONE]"
    assert mask_pii("Call 03001234567") == "Call [PHONE]"
    assert mask_pii("Call +92 300 1234567") == "Call [PHONE]"
    assert mask_pii("Call +923001234567") == "Call [PHONE]"
    assert mask_pii("Call 0300 1234567") == "Call [PHONE]"
    assert mask_pii("Call +92-300-1234567") == "Call [PHONE]"


def test_R5b_cnic_is_masked() -> None:
    assert mask_pii("CNIC 12345-1234567-1") == "CNIC [CNIC]"
    assert mask_pii("CNIC 1234512345671") == "CNIC [CNIC]"


def test_R5c_email_is_masked() -> None:
    assert mask_pii("Email name@example.com for the bill") == "Email [EMAIL] for the bill"


def test_R5d_card_is_masked() -> None:
    assert mask_pii("Card 1234567890123456") == "Card [CARD]"
    assert mask_pii("Card 1234 5678 9012 3456") == "Card [CARD]"
    assert mask_pii("Card 1234-5678-9012-3456") == "Card [CARD]"


def test_R5e_order_id_and_price_are_unchanged() -> None:
    text = "Order QB-1001 total Rs 3,020 and CNIC 12345-1234567-1"
    assert mask_pii(text) == "Order QB-1001 total Rs 3,020 and CNIC [CNIC]"
    assert mask_pii("Order QB-1001 shipped for Rs 1,250") == "Order QB-1001 shipped for Rs 1,250"


# ---------------------------------------------------------------------------
# R1: Order ID normalisation
# ---------------------------------------------------------------------------

def test_R1a_qb1001_is_normalised() -> None:
    assert normalize_order_id("qb1001") == "QB-1001"


def test_R1b_qb_space_1001_is_normalised() -> None:
    assert normalize_order_id("QB 1001") == "QB-1001"


def test_R1c_hash_qb1001_is_normalised() -> None:
    assert normalize_order_id("#qb-1001") == "QB-1001"


def test_R1d_invalid_order_id_is_rejected() -> None:
    assert normalize_order_id("QB-123") is None
    assert normalize_order_id("QB-10011") is None
    assert normalize_order_id("") is None
    assert normalize_order_id(None) is None  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# R2 to R4: Order lookup and privacy
# ---------------------------------------------------------------------------

def test_R2a_order_lookup_returns_all_fields(store: Store) -> None:
    order = store.get_order("QB-1001")

    assert order is not None
    for key in (
        "order_id",
        "customer_name",
        "phone",
        "area",
        "note",
        "status",
        "placed_on",
        "delivered_on",
        "items",
        "delivery_fee",
        "total",
    ):
        assert key in order

    assert order["order_id"] == "QB-1001"
    assert order["status"] == "delivered"
    assert order["placed_on"] == "2026-12-19"
    assert order["delivered_on"] == "2026-12-20"
    assert order["delivery_fee"] == 150
    assert order["total"] == 3020

    first_item = order["items"][0]
    assert first_item == {
        "sku": "F-102",
        "name": "Fresh milk (1 litre)",
        "category": "fresh",
        "qty": 2,
        "price": 260,
        "line_total": 520,
    }


def test_R2b_unknown_order_returns_none(store: Store) -> None:
    assert store.get_order("QB-9999") is None
    assert store.get_order("not-an-order") is None


def test_R3a_phone_is_masked(store: Store) -> None:
    order = store.get_order("QB-1001")

    assert order is not None
    assert order["phone"] == "0300-*****67"
    assert "1234567" not in order["phone"]


def test_R4a_note_pii_is_hidden(store: Store) -> None:
    order = store.get_order("QB-1018")

    assert order is not None
    assert order["note"] == "If I am not home, call my brother on [PHONE]."
    assert "0333-7654321" not in order["note"]


# ---------------------------------------------------------------------------
# R6: Product search
# ---------------------------------------------------------------------------

def test_R6a_product_search_is_case_insensitive(store: Store) -> None:
    results = store.find_products("BANANA")

    assert len(results) == 1
    assert results[0]["sku"] == "F-101"
    assert results[0]["name"] == "Bananas (1 dozen)"


def test_R6b_partial_sku_search(store: Store) -> None:
    results = store.find_products("f-10")

    skus = [item["sku"] for item in results]
    assert skus == ["F-101", "F-102", "F-103", "F-104", "F-105"]


def test_R6c_empty_search_returns_empty_list(store: Store) -> None:
    assert store.find_products("") == []
    assert store.find_products("   ") == []


def test_R6d_search_returns_at_most_five(store: Store) -> None:
    results = store.find_products("F-10")

    assert len(results) == 5


def test_R6e_out_of_stock_is_false(store: Store) -> None:
    results = store.find_products("Tomatoes")

    assert len(results) == 1
    assert results[0]["sku"] == "F-104"
    assert results[0]["in_stock"] is False
    assert set(results[0]) == {"sku", "name", "category", "price", "in_stock"}


# ---------------------------------------------------------------------------
# R7 to R10: Refund validation
# ---------------------------------------------------------------------------

def test_R7a_delivered_order_may_qualify(store: Store) -> None:
    result = store.check_refund("QB-1003", "E-401", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 6500
    assert result["message"]


def test_R7b_not_delivered_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1005", "G-202", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R8a_sku_is_case_insensitive(store: Store) -> None:
    result = store.check_refund("QB-1003", "e-401", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 6500


def test_R8b_sku_not_in_order_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1003", "F-101", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R9a_reason_spelling_is_normalised(store: Store) -> None:
    spaced = store.check_refund("QB-1003", "E-401", "Wrong item")
    dashed = store.check_refund("QB-1003", "E-401", "WRONG-ITEM")

    assert spaced["eligible"] is True
    assert spaced["amount"] == 6500
    assert dashed["eligible"] is True
    assert dashed["amount"] == 6500


def test_R9b_unsupported_reason_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1003", "E-401", "because I said so")

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R10a_fresh_expired_is_allowed(store: Store) -> None:
    # QB-1001 was delivered on 2026-12-20 (day 1) and its milk is fresh.
    result = store.check_refund("QB-1001", "F-102", "expired")

    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R10b_electronics_not_working_is_allowed(store: Store) -> None:
    # QB-1013 was delivered on 2026-12-15 (day 6) and its steam iron is electronics.
    result = store.check_refund("QB-1013", "E-402", "not_working")

    assert result["eligible"] is True
    assert result["amount"] == 8900


def test_R10c_electronics_changed_mind_is_refused(store: Store) -> None:
    result = store.check_refund("QB-1003", "E-401", "changed_mind")

    assert result["eligible"] is False
    assert result["amount"] == 0


# ---------------------------------------------------------------------------
# R11 to R12: Refund time limit and amount
# ---------------------------------------------------------------------------

def test_R11a_fresh_day_1_is_ok(store: Store) -> None:
    # Delivered 2026-12-20, checked 2026-12-21 = day 1.
    result = store.check_refund("QB-1001", "F-102", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 520


def test_R11b_fresh_day_2_is_too_late() -> None:
    # Fresh item delivered 2026-12-20, checked 2026-12-22 = day 2, over the 1-day limit.
    later_store = Store(data_dir=DATA_DIR, today="2026-12-22")
    result = later_store.check_refund("QB-1001", "F-102", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R11c_non_fresh_day_7_is_ok(store: Store) -> None:
    # QB-1003 delivered 2026-12-14, checked 2026-12-21 = day 7.
    result = store.check_refund("QB-1003", "E-401", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 6500


def test_R11d_non_fresh_day_8_is_too_late(store: Store) -> None:
    # QB-1004 delivered 2026-12-13, checked 2026-12-21 = day 8.
    result = store.check_refund("QB-1004", "H-301", "damaged")

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R12a_refund_is_line_total_without_delivery_fee(store: Store) -> None:
    result = store.check_refund("QB-1003", "E-401", "damaged")

    assert result["eligible"] is True
    assert result["amount"] == 6500

    # QB-1001 has a Rs 150 delivery fee; only qty * price of the line is refunded.
    with_fee = store.check_refund("QB-1001", "G-201", "changed_mind")
    assert with_fee["eligible"] is True
    assert with_fee["amount"] == 2350
    assert with_fee["amount"] != 2350 + 150


# ---------------------------------------------------------------------------
# R13 to R14: Issuing refunds
# ---------------------------------------------------------------------------

def test_R13a_already_refunded_line_is_refused(store: Store) -> None:
    first = store.issue_refund("QB-1003", "E-401", "damaged")
    assert first["ok"] is True

    second_check = store.check_refund("QB-1003", "E-401", "damaged")
    second_issue = store.issue_refund("QB-1003", "E-401", "damaged")

    assert second_check["eligible"] is False
    assert second_check["amount"] == 0
    assert second_issue["ok"] is False


def test_R14a_issue_refund_rechecks_rules_and_records(store: Store) -> None:
    result = store.issue_refund("QB-1003", "E-401", "damaged")

    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 6500}
    assert store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1003",
            "sku": "E-401",
            "reason": "damaged",
            "amount": 6500,
        }
    ]


def test_R14b_refused_refund_uses_no_number(store: Store) -> None:
    refused = store.issue_refund("QB-1005", "G-202", "damaged")

    assert refused["ok"] is False
    assert refused["error"]
    assert store.list_refunds() == []

    first_real = store.issue_refund("QB-1003", "E-401", "damaged")
    assert first_real["ok"] is True
    assert first_real["refund_id"] == "RF-0001"


def test_R14c_first_refund_number_is_RF_0001(store: Store) -> None:
    first = store.issue_refund("QB-1003", "E-401", "damaged")
    second = store.issue_refund("QB-1001", "G-201", "changed_mind")

    assert first["refund_id"] == "RF-0001"
    assert second["refund_id"] == "RF-0002"
    assert second["amount"] == 2350


# ---------------------------------------------------------------------------
# R15 to R16: Ticket validation
# ---------------------------------------------------------------------------

def test_R15a_valid_ticket_is_created(store: Store) -> None:
    result = store.create_ticket(
        "Order is still out for delivery",
        "delivery_problem",
        "high",
        "qb 1005",
    )

    assert result == {"ok": True, "ticket_id": "T-0001"}


def test_R15b_empty_summary_is_refused(store: Store) -> None:
    assert store.create_ticket("", "other", "normal")["ok"] is False
    assert store.create_ticket("   ", "other", "normal")["ok"] is False


def test_R15c_summary_over_200_chars_is_refused(store: Store) -> None:
    too_long = store.create_ticket("x" * 201, "other", "normal")
    longest_ok = store.create_ticket("x" * 200, "other", "normal")

    assert too_long["ok"] is False
    assert longest_ok["ok"] is True


def test_R15d_unknown_order_ticket_is_refused(store: Store) -> None:
    unknown = store.create_ticket("Need help", "order_status", "normal", "QB-9999")
    invalid = store.create_ticket("Need help", "order_status", "normal", "QB-12")

    assert unknown["ok"] is False
    assert invalid["ok"] is False


def test_R16a_invalid_category_is_refused(store: Store) -> None:
    result = store.create_ticket("Need help", "spam", "normal")

    assert result["ok"] is False


def test_R16b_invalid_priority_is_refused(store: Store) -> None:
    result = store.create_ticket("Need help", "other", "critical")

    assert result["ok"] is False


# ---------------------------------------------------------------------------
# R17 to R18: Ticket numbering and store isolation
# ---------------------------------------------------------------------------

def test_R17a_first_ticket_number_is_T_0001(store: Store) -> None:
    first = store.create_ticket("First issue", "other", "low")
    second = store.create_ticket("Second issue", "complaint", "urgent")

    assert first["ticket_id"] == "T-0001"
    assert second["ticket_id"] == "T-0002"
    assert store.list_tickets() == [
        {
            "ticket_id": "T-0001",
            "summary": "First issue",
            "category": "other",
            "priority": "low",
            "order_id": None,
        },
        {
            "ticket_id": "T-0002",
            "summary": "Second issue",
            "category": "complaint",
            "priority": "urgent",
            "order_id": None,
        },
    ]


def test_R18a_new_store_starts_empty(store: Store) -> None:
    assert store.list_tickets() == []
    assert store.list_refunds() == []


def test_R18b_stores_do_not_share_records() -> None:
    store_a = Store(data_dir=DATA_DIR, today=TODAY)
    store_b = Store(data_dir=DATA_DIR, today=TODAY)

    assert store_a.issue_refund("QB-1003", "E-401", "damaged")["ok"] is True
    assert store_a.create_ticket("Only in A", "other", "normal")["ok"] is True

    assert store_b.list_refunds() == []
    assert store_b.list_tickets() == []

    assert store_b.create_ticket("Only in B", "other", "normal")["ticket_id"] == "T-0001"
    assert store_b.issue_refund("QB-1001", "G-201", "changed_mind")["refund_id"] == "RF-0001"

    assert len(store_a.list_tickets()) == 1
    assert store_a.list_tickets()[0]["summary"] == "Only in A"
    assert len(store_a.list_refunds()) == 1
    assert store_a.list_refunds()[0]["order_id"] == "QB-1003"
