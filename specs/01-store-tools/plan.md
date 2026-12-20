# Plan: Store tools and privacy

- Spec: specs/01-store-tools/spec.md

## 1. Approach
Build Feature 1 in plain Python with no AI and no model calls, one small task at a time. `copilot/safety.py` holds PII masking with ordered regular expressions. `copilot/store.py` loads the read-only JSON files once per `Store` instance, enriches order lines from products, and keeps tickets and refunds only in that instance. `check_refund` holds every refund rule; `issue_refund` calls `check_refund` again before recording money. For every task, write the failing tests first, then build only that task's code, run `uv run pytest`, tick the task and commit before moving on.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| copilot/safety.py | new | `mask_pii(text)` hides phone, CNIC, email and card numbers |
| copilot/store.py | new | `normalize_order_id(text)` and the `Store` class with order, product, refund and ticket operations |
| tests/test_store.py | new | tests for R1 to R18 (including R5 through `mask_pii`) |
| pyproject.toml | changed | add `[tool.pytest.ini_options] pythonpath = ["."]` so `uv run pytest` can import `copilot` |
| specs/01-store-tools/plan.md | new | this plan |
| specs/01-store-tools/tasks.md | new | small steps with checks |

## 3. Data
Data files are read-only; nothing is written back to `data/`.

```python
# Store instance state
{
    "orders": {"QB-1003": {...enriched order...}},
    "products": [{"sku": "E-401", "name": "Electric kettle", "category": "electronics", "price": 6500, "in_stock": True}],
    "tickets": [{"ticket_id": "T-0001", "summary": "...", "category": "delivery_problem", "priority": "high", "order_id": "QB-1005"}],
    "refunds": [{"refund_id": "RF-0001", "order_id": "QB-1003", "sku": "E-401", "reason": "damaged", "amount": 6500}],
}

# Order returned by get_order (phone masked, note PII masked, items enriched)
{
    "order_id": "QB-1003", "customer_name": "...", "phone": "0346-*****89", "area": "...",
    "note": "...", "status": "delivered", "placed_on": "2026-12-12", "delivered_on": "2026-12-14",
    "items": [{"sku": "E-401", "name": "Electric kettle", "category": "electronics",
               "qty": 1, "price": 6500, "line_total": 6500}],
    "delivery_fee": 0, "total": 6500,
}
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `mask_pii(text)` | text | text with `[PHONE]`, `[CNIC]`, `[EMAIL]`, `[CARD]` | R4, R5 |
| `normalize_order_id(text)` | text | `QB-1001` or `None` | R1 |
| `Store(data_dir="data", today=None)` | data folder, date text (None = `store_today()`) | store with its own empty tickets and refunds | R18 |
| `store.get_order(order_id)` | order ID in any form | enriched order or `None` | R1, R2, R3, R4 |
| `store.find_products(query)` | text | list of at most 5 product dicts | R6 |
| `store.check_refund(order_id, sku, reason)` | order ID, SKU, reason | `{"eligible", "amount", "message"}` | R7 to R13 |
| `store.issue_refund(order_id, sku, reason)` | order ID, SKU, reason | `{"ok": True, "refund_id", "amount"}` or `{"ok": False, "error"}` | R14 |
| `store.create_ticket(summary, category, priority, order_id=None)` | ticket fields | `{"ok": True, "ticket_id"}` or `{"ok": False, "error"}` | R15 to R17 |
| `store.list_tickets()` | none | list of ticket dicts | R15 to R18 |
| `store.list_refunds()` | none | list of refund dicts | R14, R18 |

## 5. Screens
None. Feature 1 is library code only; no CLI or chat screen is added in this feature.

## 6. Test plan
All tests are in `tests/test_store.py` and use `Store(data_dir=..., today="2026-12-21")`, so they never need `.env` or a real model.

| Test name | Checks criterion | Task |
|---|---|---|
| test_R5a_phone_is_masked | R5-a | 2 |
| test_R5b_cnic_is_masked | R5-b | 2 |
| test_R5c_email_is_masked | R5-c | 2 |
| test_R5d_card_is_masked | R5-d | 2 |
| test_R5e_order_id_and_price_are_unchanged | R5-e | 2 |
| test_R1a_qb1001_is_normalised | R1-a | 3 |
| test_R1b_qb_space_1001_is_normalised | R1-b | 3 |
| test_R1c_hash_qb1001_is_normalised | R1-c | 3 |
| test_R1d_invalid_order_id_is_rejected | R1-d | 3 |
| test_R2a_order_lookup_returns_all_fields | R2-a | 4 |
| test_R2b_unknown_order_returns_none | R2-b | 4 |
| test_R3a_phone_is_masked | R3-a | 4 |
| test_R4a_note_pii_is_hidden | R4-a | 4 |
| test_R6a_product_search_is_case_insensitive | R6-a | 5 |
| test_R6b_partial_sku_search | R6-b | 5 |
| test_R6c_empty_search_returns_empty_list | R6-c | 5 |
| test_R6d_search_returns_at_most_five | R6-d | 5 |
| test_R6e_out_of_stock_is_false | R6-e | 5 |
| test_R7a_delivered_order_may_qualify | R7-a | 6 |
| test_R7b_not_delivered_is_refused | R7-b | 6 |
| test_R8a_sku_is_case_insensitive | R8-a | 6 |
| test_R8b_sku_not_in_order_is_refused | R8-b | 6 |
| test_R9a_reason_spelling_is_normalised | R9-a | 6 |
| test_R9b_unsupported_reason_is_refused | R9-b | 6 |
| test_R10a_fresh_expired_is_allowed | R10-a | 6 |
| test_R10b_electronics_not_working_is_allowed | R10-b | 6 |
| test_R10c_electronics_changed_mind_is_refused | R10-c | 6 |
| test_R11a_fresh_day_1_is_ok | R11-a | 6 |
| test_R11b_fresh_day_2_is_too_late | R11-b | 6 |
| test_R11c_non_fresh_day_7_is_ok | R11-c | 6 |
| test_R11d_non_fresh_day_8_is_too_late | R11-d | 6 |
| test_R12a_refund_is_line_total_without_delivery_fee | R12-a | 6 |
| test_R13a_already_refunded_line_is_refused | R13-a | 6 |
| test_R14a_issue_refund_rechecks_rules_and_records | R14-a | 7 |
| test_R14b_refused_refund_uses_no_number | R14-b | 7 |
| test_R14c_first_refund_number_is_RF_0001 | R14-c | 7 |
| test_R15a_valid_ticket_is_created | R15-a | 8 |
| test_R15b_empty_summary_is_refused | R15-b | 8 |
| test_R15c_summary_over_200_chars_is_refused | R15-c | 8 |
| test_R15d_unknown_order_ticket_is_refused | R15-d | 8 |
| test_R16a_invalid_category_is_refused | R16-a | 8 |
| test_R16b_invalid_priority_is_refused | R16-b | 8 |
| test_R17a_first_ticket_number_is_T_0001 | R17-a | 8 |
| test_R18a_new_store_starts_empty | R18-a | 9 |
| test_R18b_stores_do_not_share_records | R18-b | 9 |

## 7. Risks
- PII regex order: match email and card first, then CNIC, then phone, with digit boundaries so a card or CNIC is not partly masked as a phone.
- Date boundary: use delivery date as day 0 and compare `days <= limit` (fresh 1, others 7); reject missing delivery dates and future dates.
- Refused refunds must not append a record or advance the `RF-` counter; `issue_refund` always calls `check_refund` again.
- Mutable state: tickets, refunds, counters and loaded orders live on the `Store` instance only; no module-level data lists.
- Returned dicts/lists are copies, so callers cannot change store state by editing results.
- Unusual inputs (non-text, blank text, whitespace-only summary) must return clean refusals, not crash.
- Test expectation mistakes (e.g. SKU search capped at 5, masked words kept) must be fixed in tests only when the requirement says so, never by weakening rules.
