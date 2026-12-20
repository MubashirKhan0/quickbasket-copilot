from copilot.safety import mask_pii
from copilot.store import normalize_order_id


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
