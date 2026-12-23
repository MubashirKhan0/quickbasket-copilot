# Plan: Tickets, handover and staff desk

- Spec: `phase-2/specs/06-tickets-staff-desk/spec.md`
- Feature: 06 (Phase 2), after Feature 5 (`c68d26d`) and folder cleanup (`1b33a8a`).

## 1. What exists before this feature
- `copilot/tickets.py` has the minimal Feature 5 in-memory desk: `REASONS`, `STATUSES`, `MOVES`, `detect_handover`, `TicketDesk(db_path=":memory:")` with `create`, `get`, `for_customer`, `open_tickets`, `set_status`, `reply`, `add_note` (list-backed, T7 reuse, masking).
- `copilot/store.py` keeps orders/products/policies in memory plus in-memory refunds and Phase 1 tickets (`create_ticket`, `list_tickets`, `issue_refund`, `check_refund`); no SQLite.
- `copilot/customer_agent.py` creates tickets via `request_refund` (over Rs 1,000 refund ticket) and `create_ticket`; table `TicketDesk` has no triage or SQLite yet. `build_customer_agent` receives `model`.
- `copilot/api.py` creates default desk with `TicketDesk(db_path=DB_PATH)`, default store with `Store(today=store_today())`, handover before agent, T9 footer, logs for ticket/refund/escalate. `/api/tickets` uses `desk.for_customer`.
- `copilot/cli.py` has `chat`, `triage`, `logs`, `rebuild-index`; no staff commands.
- `copilot/logs.py` already registers Phase 2 events (`login`, `escalated`, `ticket_created`, `ticket_updated`, `refund_paid`, `refund_ticket`, `rate_limited`).
- `.gitignore` already ignores `db/`.
- `.env` / `.env.example` already have `DB_PATH=db/quickbasket.db` and `STORE_TODAY=2026-12-21`.

## 2. Design decisions
- **SQLite only, no new packages** (`sqlite3` stdlib). One DB file (`DB_PATH`, default `db/quickbasket.db`) with separate tables:
  - `tickets` (TicketDesk): `ticket_id` PK, `customer_id`, `order_id`, `category`, `priority`, `status`, `reason`, `summary`, `chat_summary`, `created_at`, `updated_at`, `staff_reply`, `internal_note`, `refund_json`.
  - `refunds` (Store): `refund_id` PK, `order_id`, `sku`, `reason`, `amount`.
  - `store_tickets` (Store Phase 1 tickets): `ticket_id` PK, `summary`, `category`, `priority`, `order_id`.
- **Connection handling**: `:memory:` uses one persistent connection with `check_same_thread=False` and a lock (FastAPI TestClient runs endpoint handlers in worker threads); file paths open/close a connection per operation with `sqlite3.Row`, committing writes, and create the parent folder if missing. This lets two desk/store instances on the same file see each other's data.
- **Ticket numbering**: next ID from max numeric suffix of existing ticket_ids (`T-0001`, `T-0002`, ...); refund numbering from existing count (`RF-0001`, ...). Never reuse IDs.
- **T6 triage in `TicketDesk.create`**:
  - `TicketDesk.__init__(db_path=":memory:", model=None, triage_model=None)` keeps `self.model` / `self.triage_model` property; `create(..., model=None)` can also pass a model.
  - Check T7 duplicate reuse first (no triage, no extra model call). For a new ticket, if a model is available, call `triage_message(clean_chat_summary or clean_summary, model)`; catch every exception and fall back to given defaults.
  - On success: `category = triage.category` (validated), `priority = higher(given/T4/reason priority, triage.priority)`, `summary = mask_pii(triage.summary)[:200] or clean_summary`, `order_id = linked or normalize_order_id(triage.order_id)` when none was given. Reuse `apply_priority_rules` inside `triage_message` (R20-R23).
  - `language` and `needs_human` are not added to the T2 ticket dict to keep the exact ticket contract; triage's category/priority/summary/order_id are applied.
  - API and customer agent sync the triage model onto the desk only if the desk does not already have one (so fakes passed in tests are used).
- **Store persistence**: `Store(data_dir="data", today=None, db_path=None)`; when `db_path` is given, create parent dir, load refunds and Phase 1 tickets at init, and write on `issue_refund` and `create_ticket`; `check_refund` keeps using `self._refunds` (loaded from DB), preserving R13 across restarts. `db_path=None` keeps current in-memory behavior.
- **Refund ticket approve/reject**:
  - `approve_refund_ticket(desk, store, ticket_id)`: validate ticket exists, is refund ticket, not resolved/closed, has order_id + refund `{sku, amount, refund_reason}`; call `store.issue_refund(order_id, sku, refund_reason)` (all rules rechecked by store); on failure return `{"ok": False, "error": ...}` with ticket unchanged; on success `desk.set_status(ticket_id, "resolved")` and return `{"ok": True, "refund_id", "amount"}`.
  - `reject_refund_ticket(desk, ticket_id, reason)`: validate ticket exists, is refund ticket, status not resolved/closed, non-empty reason; `desk.reply(ticket_id, reason)` (masks PII, sets waiting_on_customer) then `desk.set_status(ticket_id, "resolved")`; return `{"ok": True}` or error.
- **Staff CLI** (`copilot/cli.py`):
  - `get_db_path()` = `os.getenv("DB_PATH", "").strip() or "db/quickbasket.db"`.
  - `get_desk()` = `TicketDesk(db_path=get_db_path())`; `get_store()` = `Store(today=config_module.store_today(), db_path=get_db_path())`.
  - Parser adds `staff` subcommands: `tickets`; `ticket T-0001`; `reply T-0001 text...`; `status T-0001 status`; `approve T-0001`; `reject T-0001 reason...`.
  - `run_staff_*` helpers take optional `desk`, `store`, `output_fn=print`, `log_path=None` (defaults `DEFAULT_LOG_PATH` at call time for test monkeypatching); they print clear lines and return 0/1 exit codes.
  - `tickets` line format: `T-0001 | urgent | open | C-101 | safety | summary`; empty list prints `No open tickets.`. `ticket` prints labelled fields including refund details when present. Errors print `Error: ...` and return 1. Main catches `(RuntimeError, ValueError)` as `Configuration error: ...`, other exceptions as `Error: ...`.
  - Successful reply/status/reject/approve log `ticket_updated` (ticket_id, status, customer_id); approve also logs `refund_paid` (refund_id, amount, ticket_id, customer_id). Log path default `logs/copilot.jsonl`; no raw PII/secrets.
- **API updates** (minimal, preserve Phase 1/Feature 5):
  - Default store uses `Store(today=store_today(), db_path=_db_path())`; default desk uses `TicketDesk(db_path=_db_path())`. Env `DB_PATH` default `db/quickbasket.db`.
  - Before handover `desk.create` in `/api/chat`, set desk triage model from `_get_app_model()` if the desk has none.
  - `build_customer_agent` passes its `model` as desk triage model if the desk has none; `create_ticket`/`request_refund` continue calling `desk.create` unchanged.
  - Keep all Phase 1 routes/dependencies and existing Feature 5 behavior/tests unchanged.
- **Logs**: `logs.py` already has event levels; use existing `safe_log_event`. `T12` staff events from CLI; `ticket_created` etc already logged by API/agent. Do not log triage failures as errors (fallback is expected).

## 3. Files and functions
| File | Change |
|---|---|
| `copilot/tickets.py` | Full SQLite `TicketDesk(db_path=":memory:", model=None, triage_model=None)` with T1-T3/T6/T7/T10/T11 methods; `approve_refund_ticket`, `reject_refund_ticket`; keep `REASONS`, `STATUSES`, `MOVES`, `detect_handover`. |
| `copilot/store.py` | `Store(data_dir="data", today=None, db_path=None)`; SQLite persistence for refunds and Phase 1 store tickets; preserve in-memory behavior when `db_path=None`. |
| `copilot/customer_agent.py` | In `build_customer_agent`, give the desk the model for triage when it has none; no tool signature changes. |
| `copilot/api.py` | Default store/desk use DB path from `DB_PATH`; sync desk triage model before API handover `create`; keep endpoints/behavior. |
| `copilot/cli.py` | Add `get_db_path`, `get_desk`, `get_store`, `run_staff_*` helpers, `staff` parser/dispatch, staff logging; keep existing commands unchanged. |
| `copilot/logs.py` | No new event names needed (already added in Feature 5); verify `EVENT_LEVELS`. |
| `tests/test_tickets.py` | New offline tests for T1-T13/X3/T6 incl. SQLite persistence, triage fallback/duplicate skip, approve/reject, CLI staff commands and logs. |
| `tests/test_api_phase2.py` | Add 2-3 API tests: handover triage uses fake model and fallback; DB_PATH persistence across app/desk restart; customer tickets never expose internal notes/approve endpoints. |
| `phase-2/specs/06-tickets-staff-desk/*` | Spec/plan/tasks only in this docs step. |

## 4. Test plan (offline; `FakeChatModel(structured_outputs=[TicketTriage(...)])`, `tmp_path` SQLite, `capsys`)
`tests/test_tickets.py`:
1. `test_T1_ticket_persists_across_desk_instances_and_numbering_continues` — T1-a.
2. `test_T1_store_db_persists_refunds_enforces_R13_and_continues_numbering` — T1-b/X3.
3. `test_T1_store_db_persists_phase1_tickets_and_memory_mode_unchanged` — X3-a.
4. `test_T1_db_parent_folder_is_created` — T1-c.
5. `test_T2_ticket_has_full_fields_masks_pii_and_stores_refund_details` — T2-a.
6. `test_T3_allowed_and_disallowed_status_moves_persist` — T3-a (parametrized moves).
7. `test_T4_reasons_and_detect_handover_order` — T4-a.
8. `test_T5_handover_phrases_capitals_extra_spaces` — T5-a.
9. `test_T6_triage_sets_category_summary_order_and_keeps_higher_priority` — T6-a.
10. `test_T6_triage_failure_or_missing_model_falls_back_to_defaults` — T6-b.
11. `test_T6_duplicate_reuse_does_not_consume_triage_output` — T6-c.
12. `test_T7_reuse_adds_note_persists_and_isolates_customer_or_closed_ticket` — T7-a/T7-b.
13. `test_T10_for_customer_only_own_and_only_five_fields` — T10-a.
14. `test_T11_open_tickets_priority_then_oldest_and_excludes_resolved_closed` — T11-a.
15. `test_T11_reply_and_note_mask_pii_and_persist` — T11-b.
16. `test_T11_approve_refund_ticket_pays_resolves_and_persists` — T11-c.
17. `test_T11_approve_refund_ticket_rechecks_rules_no_pay_when_ineligible` — T11-d.
18. `test_T11_reject_refund_ticket_sets_reply_resolves_and_rejects_invalid` — T11-e.
19. `test_T11_cli_staff_tickets_and_ticket_show_details_in_order` — T11-f.
20. `test_T11_cli_staff_reply_and_status_log_ticket_updated` — T11-f/T12-a.
21. `test_T11_cli_staff_approve_and_reject_refund_ticket_log_and_errors` — T11-f/T12-a.
22. `test_T13_customer_routes_tools_have_no_approve_or_status_actions` — T13-a.
`tests/test_api_phase2.py` additions:
23. `test_T6_api_handover_applies_triage_and_priority_floor` — T6-a via `create_app(model=FakeChatModel(structured_outputs=[...], script=[...]))`, existing `desk=TicketDesk(":memory:")`.
24. `test_T1_api_default_desk_and_store_use_temp_sqlite_db_path` — monkeypatch `DB_PATH`/`STORE_TODAY`, `create_app(...)` with fake deps or default desk; verify handover ticket persisted in DB file / new desk sees it.
25. `test_T13_api_tickets_never_expose_internal_note_or_approve_endpoints` — no `/api/tickets/...` status/approve route; `/api/tickets` fields limited.

Existing Feature 5 tests must stay green; `TicketDesk(":memory:")` with no model must behave exactly as before (triage skipped, priorities/summaries unchanged). Full suite `uv run pytest -q` at the end.

## 5. Commands
- `uv run pytest tests/test_tickets.py -q` (feature tests)
- `uv run pytest -q` (full suite)
- Manual smoke (optional, uses local `.env`): `uv run python -m copilot.cli staff tickets`, `uv run uvicorn copilot.api:create_app --factory --reload`.

## 6. Risks / guardrails
- Do not change Phase 1 contract names or weaken guardrails; existing 244 tests must remain green.
- Do not log session tokens, keys or raw PII; triage input is masked before reaching the model.
- Never create a model inside `tickets.py`/`store.py`/`cli.py` except existing `get_model` seams; use passed models/fakes in tests.
- `.env` and `db/` remain ignored and never committed.
