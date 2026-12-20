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
