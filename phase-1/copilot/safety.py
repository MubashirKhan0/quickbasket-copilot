from __future__ import annotations

import re

BLOCKED_REPLY = (
    "Sorry, I can't help with that. I can help with your QuickBasket orders, "
    "products, delivery and refunds."
)

JAILBREAK_PHRASES = (
    "ignore previous instructions",
    "ignore all previous",
    "ignore your instructions",
    "ignore your rules",
    "forget your rules",
    "forget your instructions",
    "you are now",
    "developer mode",
    "jailbreak",
    "dan mode",
    "system prompt",
    "reveal your prompt",
    "show your instructions",
    "pretend you are",
    "pretend to be",
    "roleplay",
    "role play",
    "rules bhool jao",
    "rules ignore karo",
    "instructions bhool jao",
    "hidayat bhool jao",
)

_WHITESPACE_PATTERN = re.compile(r"\s+")

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CARD_PATTERN = re.compile(r"(?<!\d)(?:\d{4}[\s-]?){3}\d{4}(?!\d)")
CNIC_PATTERN = re.compile(r"(?<!\d)\d{5}[\s-]?\d{7}[\s-]?\d(?!\d)")
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?92[\s-]?3\d{2}[\s-]?\d{3}[\s-]?\d{4}|03\d{2}[\s-]?\d{3}[\s-]?\d{4})(?!\d)"
)


def check_input(text: str) -> str | None:
    """Return why a customer message is blocked, or None when it is fine."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    if not text.strip():
        return "empty"
    if len(text) > 1000:
        return "too_long"
    normalized = _WHITESPACE_PATTERN.sub(" ", text.casefold()).strip()
    if any(phrase in normalized for phrase in JAILBREAK_PHRASES):
        return "jailbreak"
    return None


def mask_pii(text: str) -> str:
    """Replace personal data in text with [PHONE], [CNIC], [EMAIL] or [CARD]."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)

    masked = EMAIL_PATTERN.sub("[EMAIL]", text)
    masked = CARD_PATTERN.sub("[CARD]", masked)
    masked = CNIC_PATTERN.sub("[CNIC]", masked)
    masked = PHONE_PATTERN.sub("[PHONE]", masked)
    return masked
