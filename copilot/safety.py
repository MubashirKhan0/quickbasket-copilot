from __future__ import annotations

import re

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CARD_PATTERN = re.compile(r"(?<!\d)(?:\d{4}[\s-]?){3}\d{4}(?!\d)")
CNIC_PATTERN = re.compile(r"(?<!\d)\d{5}[\s-]?\d{7}[\s-]?\d(?!\d)")
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?92[\s-]?3\d{2}[\s-]?\d{3}[\s-]?\d{4}|03\d{2}[\s-]?\d{3}[\s-]?\d{4})(?!\d)"
)


def mask_pii(text: str) -> str:
    """Replace personal data in text with [PHONE], [CNIC], [EMAIL] or [CARD]."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)

    masked = EMAIL_PATTERN.sub("[EMAIL]", text)
    masked = CARD_PATTERN.sub("[CARD]", masked)
    masked = CNIC_PATTERN.sub("[CNIC]", masked)
    masked = PHONE_PATTERN.sub("[PHONE]", masked)
    return masked
