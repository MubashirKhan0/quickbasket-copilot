from __future__ import annotations

import re

ORDER_ID_PATTERN = re.compile(r"^#?\s*QB(?:\s*-\s*|\s*)?(\d{4})$", re.IGNORECASE)


def normalize_order_id(text: str) -> str | None:
    """Turn accepted order ID spellings into QB-1001, or return None."""
    if not isinstance(text, str):
        return None

    match = ORDER_ID_PATTERN.match(text.strip())
    if match is None:
        return None
    return f"QB-{match.group(1)}"
