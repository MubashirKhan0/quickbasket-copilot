# Plan: Customer agent and backend

- Spec: phase-2/specs/05-customer-agent-backend/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Add a customer-facing assistant built with LangChain `create_agent`, `context_schema=CustomerContext`, exactly 8 tools and middleware adapted from Phase 1 (input guard, PII, leak guard, model/tool limits, runtime logging) with `customer_id` added to every log line. The tools always read `runtime.context.customer_id`, restrict orders/refunds/tickets to that customer, and handle small refunds in code (`<= Rs 1,000` paid via `store.issue_refund`, `> Rs 1,000` becomes a `refund_review` ticket via the desk). `chat_once` runs one message on thread `customer_id:chat_id` with the customer context and extracts this turn's sources/ticket from tool results.

Extend `copilot/api.py` with `/api/health`, `/api/login`, `/api/logout`, `/api/chat`, `/api/tickets`, keeping all Phase 1 endpoints and static UI unchanged. Sessions are random tokens in memory per app; login lockout (G16), chat rate limit (G15), CORS allow-list and ticket-footer formatting live in `api.py`. `POST /api/chat` authenticates, applies G15, runs `detect_handover(message)` and creates a handover ticket before calling `chat_once`, then appends the T9 ticket footer and returns `{chat_id, reply, sources, ticket}`.

Because Feature 6 owns the full ticket desk, Feature 5 adds a small in-memory `copilot/tickets.py` core (`REASONS`, `STATUSES`, `MOVES`, `detect_handover`, basic `TicketDesk` with create/get/for_customer/add_note/set_status/reply and T7 duplicate reuse). Feature 6 will extend this module with SQLite, triage, refund-ticket approve/reject and staff CLI commands.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/customer_agent.py` | new | Customer loading/login check, `CustomerContext`, `CUSTOMER_TOOL_NAMES`, 8 tools, instructions, middleware, `build_customer_agent`, `chat_once`. |
| `copilot/tickets.py` | new (minimal core) | `REASONS`, `STATUSES`, `MOVES`, `detect_handover`, basic in-memory `TicketDesk` (create/get/for_customer/add_note/set_status/reply). Full T1–T13 in Feature 6. |
| `copilot/api.py` | changed | New `create_app(...)` signature; `/api/health`, `/api/login`, `/api/logout`, `/api/chat`, `/api/tickets`; auth tokens, G15/G16, CORS, T4 handover, T9 footer, safe error handling. Keeps Phase 1 endpoints. |
| `tests/test_customer_agent.py` | new | A1, A3–A7, A9, A11, A12, T4/T5/T7/T8, G3/G4/G6/G17 tests with offline fakes. |
| `tests/test_api_phase2.py` | new | A1–A3, A6, A8–A12, T4/T9, G3/G4/G15/G16 tests with `TestClient(create_app(...fakes...))`. |
| `phase-2/specs/05-customer-agent-backend/*` | new | This spec, plan and tasks. |

Phase 1 files (`copilot/agent.py`, `safety.py`, `triage.py`, `store.py`, `logs.py`, `cli.py`, `static/*`) are not modified in Feature 5, except `api.py` additions that preserve all Phase 1 routes and dependencies.

## 3. Data
Settings read in Feature 5 (keys only read by `config.py`):
```env
MAX_MESSAGES_PER_10_MIN=20
FRONTEND_ORIGIN=http://localhost:3000
MIN_SCORE=0.6
```
`create_app` signature:
```python
create_app(
    model=None,
    store=None,
    desk=None,
    search=None,
    customers=None,
    log_path="logs/copilot.jsonl",
    frontend_origin=None,
    max_messages=None,
)
```
Anything left `None` is built lazily from settings (model via `config.get_model`, store via `Store(today=store_today())`, customers via `load_customers()`, desk via `TicketDesk(db_path=os.getenv("DB_PATH", "db/quickbasket.db"))`, search via `HelpSearch(get_vector_client(), get_embeddings(), collection=namespace, min_score=MIN_SCORE)`). Importing/creating the app must not call real models or Pinecone.

`CustomerContext`:
```python
@dataclass
class CustomerContext:
    customer_id: str
```

`CUSTOMER_TOOL_NAMES`:
```python
["search_help", "get_my_orders", "get_order", "find_products",
 "check_refund", "request_refund", "create_ticket", "check_my_tickets"]
```

Tool results (JSON strings):
```json
search_help: {"found": true, "results": [{"text", "source", "file", "score"}], "error": null}
get_my_orders: [{"order_id": "QB-1001", "placed_on": "...", "status": "delivered", "total": 3020}]
get_order: {"ok": true, "found": true, ...phase1 order...} or {"found": false, "message": "No order found with ID QB-1002."}
find_products: [{"sku", "name", "category", "price", "in_stock"}]
check_refund: {"eligible": bool, "amount": int, "message": str}
request_refund: {"result": "paid", "refund_id": "RF-0001", "amount": 520}
              or {"result": "ticket", "ticket_id": "T-0001", "status": "open", "amount": 2350}
              or {"result": "refused", "message": "..."}
create_ticket: {"ok": true, "ticket_id": "T-0001", "status": "open", "existing": false} or {"ok": false, "error": "..."}
check_my_tickets: [{"ticket_id", "status", "summary", "order_id", "staff_reply"}]
```

`chat_once(agent, customer_id, chat_id, message)` returns:
```json
{"reply": "...", "sources": ["Refund policy › Fresh items"], "ticket": {"ticket_id": "T-0001", "status": "open"}}
```
It invokes the agent with thread ID `f"{customer_id}:{chat_id}"`, `context=CustomerContext(customer_id)`, and extracts sources/ticket only from ToolMessages after the last HumanMessage of this call.

API request/response shapes:
```json
POST /api/login   {"customer_id": "C-101", "last4": "4567"}
               -> 200 {"token": "…", "customer_id": "C-101", "name": "Ayesha Siddiqui"}
               -> 401 {"detail": "Wrong customer ID or digits."} | 429 {"detail": "..."}
POST /api/logout  Authorization: Bearer <token> -> {"ok": true}
POST /api/chat    Authorization + {"chat_id": "chat-1", "message": "..."}
               -> 200 {"chat_id": "chat-1", "reply": "...", "sources": ["..."], "ticket": null}
GET  /api/tickets Authorization -> {"tickets": [...]}
GET  /api/health  -> {"status": "ok"}
```
T9 footer: `"\n\nTicket T-0001 (open). Our team replies within 24 hours."` appended when a ticket was created or found (skip duplicate if the reply already ends with the same phrase).

Log events (all customer lines include `customer_id`, `thread_id` when in chat):
```json
{"event": "login", "level": "INFO", "customer_id": "C-101", "ok": true}
{"event": "login", "level": "WARNING", "customer_id": "C-101", "ok": false}
{"event": "ticket_created", "level": "INFO", "customer_id": "C-101", "ticket_id": "T-0001", "reason": "asked_for_human", "priority": "normal"}
{"event": "escalated", "level": "INFO", "customer_id": "C-101", "ticket_id": "T-0001", "reason": "asked_for_human"}
{"event": "refund_paid", "level": "INFO", "customer_id": "C-101", "refund_id": "RF-0001", "amount": 520}
{"event": "refund_ticket", "level": "INFO", "customer_id": "C-101", "ticket_id": "T-0001", "amount": 2350}
{"event": "rate_limited", "level": "WARNING", "customer_id": "C-101"}
```
Phase 1 events (`message_in`, `message_out`, `tool_call`, `guardrail_blocked`, `prompt_leak_blocked`, `chat_flagged`, `error`) also include `customer_id` for customer assistant lines.

Minimal Feature 5 ticket dict (Feature 6 finalizes T2 fields):
```json
{
  "ticket_id": "T-0001", "customer_id": "C-101", "order_id": null,
  "category": "other", "priority": "normal", "status": "open",
  "reason": "asked_for_human", "summary": "...", "chat_summary": "...",
  "created_at": "...", "updated_at": "...", "staff_reply": "", "internal_note": "",
  "refund": null
}
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `load_customers(path="data/customers.json")` | path | `{customer_id: customer dict}`; all 25 customers; fallback to project `data/` for default path | A1 |
| `check_login(customers, customer_id, last4)` | customers dict, id, digits | `True` only if ID exists and `last4` equals last 4 digits of phone (digits-only comparison); else `False` | A1 |
| `CustomerContext` | `customer_id` | dataclass passed as agent context | A3, G14 |
| `CUSTOMER_TOOL_NAMES` | — | exact 8 tool names in A4 order | A4 |
| `build_customer_agent(model, store, desk, search, customers, checkpointer=None, log_path="logs/copilot.jsonl")` | deps | `create_agent` with `context_schema=CustomerContext`, 8 tools, A5 instructions, Phase 1 guardrails + customer limits | A4–A7, G1–G7, G9, G13, G14, G17 |
| `chat_once(agent, customer_id, chat_id, message)` | agent, ids, text | `{"reply", "sources", "ticket"}`; thread `customer_id:chat_id`, context `CustomerContext(customer_id)` | A6, A9 |
| `detect_handover(text)` | message | `"safety"` → `"legal"` → `"asked_for_human"` → `None`; reuses R21/R22 word patterns and T5 phrases | T4, T5 |
| `TicketDesk(db_path=":memory:")` (minimal Feature 5 core) | path | in-memory desk with `create`, `get`, `for_customer`, `add_note`, `set_status`, `reply`; T2/T3/T7 basics; default priority from `REASONS`, higher of given/REASONS kept | T2, T3, T7 |
| `create_app(...)` | fakes/settings | FastAPI app with Phase 1 routes + `/api/health`, `/api/login`, `/api/logout`, `/api/chat`, `/api/tickets`; per-app sessions, login failures, chat timestamps; CORS allow-list | A2, A8–A10, G15, G16 |
| API `/api/login` | body | verifies via `check_login`, token via `secrets.token_urlsafe(32)`, logs `login`; G16 lock after 5 wrong in 10 min → 429 + `rate_limited` | A1, A2, G16 |
| API `/api/chat` | Bearer + body | auth → G15 → `detect_handover` ticket (before agent) → `chat_once` → merge ticket, append T9 footer, safe errors/logs | A3, A6, A9, A11, T4, T9, G15 |
| API `/api/tickets` | Bearer | `desk.for_customer(customer_id)` → `{"tickets": [...]}` | A8, T10 |

Middleware order in `build_customer_agent`:
1. Customer runtime/logging middleware (`before_agent` `message_in`, `after_agent` `message_out`, `wrap_tool_call` logs `tool_call` with `ok`/`ms`, catches exceptions → ToolMessage apology/offer-ticket instruction + `error` log).
2. Customer input guard (`check_input`; blocked → log `guardrail_blocked` + tracker + jump-to-end with `BLOCKED_REPLY`; never calls model).
3. `CopilotPIIMiddleware()` reusable from Phase 1 (mask on input/output/tool results).
4. Customer leak guard (contains `QB-SECRET-7731` → log `prompt_leak_blocked`, tracker, replace with `BLOCKED_REPLY`, keep message metadata/tool calls, jump-to-end).
5. `CustomerRefundRequestLimitMiddleware` (`ToolCallLimitMiddleware(tool_name="request_refund", thread_limit=2, exit_behavior="end")` with polite final reply).
6. `PoliteModelCallLimitMiddleware` reusable from Phase 1 (`run_limit=8`, polite final reply).

Tracker (`CustomerGuardrailTracker`) counts blocked messages per thread; at 3, calls `desk.create(customer_id, "chat_flagged", "Chat blocked 3 times", category="other", priority="high")`, logs `chat_flagged`, `ticket_created` (if new) and `escalated`; marks chat flagged once.

Tool rules:
- All tools take `runtime: ToolRuntime` (injected, not a schema input) and resolve `customer_id = runtime.context.customer_id`; missing context returns a safe validation error/empty result, never another customer's data.
- `search_help(query)` → `_json(search.search(query))`.
- `get_my_orders(runtime)` → iterate the customer's `order_ids`; `store.get_order`; return only existing orders with the 4 fields.
- `get_order(order_id, runtime)` → Phase 1 validation/result for own order; if unknown or not in customer's order IDs: `{"found": false, "message": f"No order found with ID {normalized}."}` (same for invalid ownership); malformed ID gets Phase 1 validation error.
- `find_products(query)` → Phase 1 validation + `store.find_products`.
- `check_refund(order_id, sku, reason, runtime)` → Phase 1 validation/canonical reason; if valid ID not owned: return unknown-order dict `{"eligible": false, "amount": 0, "message": "Order not found."}`; else `store.check_refund`.
- `request_refund(order_id, sku, reason, runtime)` → validate; ownership check; `store.check_refund`; refused → `{"result": "refused", "message": ...}`; eligible `amount <= 1000` → `store.issue_refund`, on ok log `refund_paid` and return paid, on failure return refused; eligible `amount > 1000` → `desk.create(customer_id, "refund_review", summary, category="refund", priority="high", order_id, chat_summary, refund={"sku", "amount", "refund_reason"})`, log `refund_ticket` + ticket logs, return ticket. Desk errors raise so runtime middleware turns them into a safe tool apology; nothing is paid.
- `create_ticket(summary, reason, order_id, runtime)` → validate summary 1..200; reason must be one of `not_found`, `asked_for_human`, `safety`, `legal`; optional order_id must belong to the customer else `{"ok": false, "error": "Order not found."}`; call `desk.create(customer_id, reason, summary, priority=None, order_id=normalized, chat_summary=mask_pii(summary)[:500])`; return desk result JSON; log `ticket_created` (if new) and `escalated` on ok.
- `check_my_tickets(runtime)` → `_json(desk.for_customer(customer_id))`.

Tool results/sources extraction in `chat_once`:
- Find messages after the last HumanMessage; for each ToolMessage named `search_help`, parse JSON: if `found` true, append each result's `source` string (dedupe preserving order). If tool name missing, fall back to JSON shape inspection.
- For `create_ticket` result dict with `ok: true` and `ticket_id`: ticket `{"ticket_id", "status": status or "open"}`.
- For `request_refund` result dict with `result == "ticket"`: ticket `{"ticket_id", "status": status or "open"}`.
- Reply is the last AI message text; if none, empty string.

## 5. Screens and commands
No new web screens in Feature 5 (Feature 7 builds `web/`). API backend only:
- `uv run uvicorn copilot.api:create_app --factory --reload` (backend on `http://localhost:8000`, docs at `/docs`).
- Existing `uv run python -m copilot.cli rebuild-index` and `uv run python -m copilot.config rag` stay working.
- Phase 1 staff terminal chat `uv run python -m copilot.cli chat` and Phase 1 static page at `/` keep working.

## 6. Test plan
All tests offline: `FakeChatModel` (scripted), `fake_embeddings()` + `memory_pinecone()` + `HelpSearch` from Feature 4, minimal `TicketDesk(":memory:")`, and `TestClient(create_app(...fakes...))`. Pinecone settings env fixture sets `PINECONE_INDEX=test-help`, `PINECONE_NAMESPACE=test-ns`, `PINECONE_CLOUD=aws`, `PINECONE_REGION=us-east-1`; logs use `tmp_path`.

| Test name | Criterion | Test file |
|---|---|---|
| `test_A1a_load_customers_returns_all_25_customers` | A1-a | tests/test_customer_agent.py |
| `test_A1b_check_login_accepts_correct_id_and_last4_only` | A1-a | tests/test_customer_agent.py |
| `test_A4a_customer_tool_names_are_exactly_the_eight_tools` | A4-a | tests/test_customer_agent.py |
| `test_A4b_build_customer_agent_has_eight_tools_with_descriptions` | A4-a | tests/test_customer_agent.py |
| `test_A5_instructions_cover_help_sources_language_security_and_tickets` | A5-a | tests/test_customer_agent.py |
| `test_A4c_get_my_orders_lists_only_own_order_fields` | A4-b | tests/test_customer_agent.py |
| `test_A7a_get_order_other_customer_order_matches_unknown_order` | A7-a | tests/test_customer_agent.py |
| `test_A7b_check_refund_and_request_refund_other_customer_match_unknown` | A7-a | tests/test_customer_agent.py |
| `test_T8a_request_refund_1000_or_less_is_paid_automatically` | T8-a | tests/test_customer_agent.py |
| `test_T8b_request_refund_over_1000_becomes_refund_ticket_without_paying` | T8-b | tests/test_customer_agent.py |
| `test_T8c_request_refund_exactly_1000_is_paid_and_1001_is_ticket` | T8-c | tests/test_customer_agent.py |
| `test_T8d_request_refund_not_eligible_is_refused_and_nothing_created` | T8-d | tests/test_customer_agent.py |
| `test_A6a_chat_once_uses_customer_thread_id_and_context` | A6-a | tests/test_customer_agent.py |
| `test_A6b_same_chat_remembers_but_other_chat_and_customer_isolated` | A6-a | tests/test_customer_agent.py |
| `test_A9a_chat_once_collects_sources_and_ticket_from_tool_results` | A9-a | tests/test_customer_agent.py |
| `test_A11a_tool_failure_is_caught_logged_and_chat_continues` | A11-a | tests/test_customer_agent.py |
| `test_A12a_customer_logs_include_customer_id_mask_pii_and_no_leak` | A12-a | tests/test_customer_agent.py |
| `test_T4a_detect_handover_checks_safety_then_legal_then_person` | T4-a | tests/test_customer_agent.py |
| `test_T5a_detect_handover_accepts_roman_urdu_and_extra_spaces` | T5-a | tests/test_customer_agent.py |
| `test_T7a_second_handover_without_order_reuses_open_ticket` | T7-a | tests/test_customer_agent.py |
| `test_G3a_blocked_message_returns_blocked_reply_without_model_call` | G3-a | tests/test_customer_agent.py |
| `test_G4a_three_blocked_messages_create_one_chat_flagged_ticket` | G4-a | tests/test_customer_agent.py |
| `test_G6a_leaking_reply_is_replaced_and_logged_with_customer_id` | G6-a | tests/test_customer_agent.py |
| `test_G17a_third_request_refund_in_same_chat_stops_politely` | G17-a | tests/test_customer_agent.py |
| `test_A8_api_health_returns_ok_without_token` | A8 | tests/test_api_phase2.py |
| `test_A1_login_success_returns_token_customer_id_name_and_logs_login` | A1, A2, A12 | tests/test_api_phase2.py |
| `test_A1_wrong_id_and_wrong_digits_get_same_401_message` | A1-b | tests/test_api_phase2.py |
| `test_A2_logout_invalidates_token` | A2-a | tests/test_api_phase2.py |
| `test_A2_protected_endpoints_refuse_missing_or_bad_token` | A2-a | tests/test_api_phase2.py |
| `test_A9_chat_returns_chat_id_reply_sources_and_ticket` | A9-a | tests/test_api_phase2.py |
| `test_A9_get_tickets_lists_only_session_customer_tickets` | A8, A9 | tests/test_api_phase2.py |
| `test_A10_cors_allows_only_configured_frontend_origin` | A10-a | tests/test_api_phase2.py |
| `test_A6_chat_memory_isolated_between_chats_and_customers` | A6-a | tests/test_api_phase2.py |
| `test_A3_message_cannot_switch_customer_only_session_counts` | A3-a | tests/test_api_phase2.py |
| `test_T4_T9_asked_for_human_creates_ticket_and_reply_ends_with_ticket_details` | T4-a, T9-a | tests/test_api_phase2.py |
| `test_T4_safety_handover_creates_urgent_ticket` | T4-a | tests/test_api_phase2.py |
| `test_T4_legal_handover_creates_high_ticket` | T4-a | tests/test_api_phase2.py |
| `test_T9_ticket_created_by_agent_appends_ticket_number_status_and_24_hours` | T9-a | tests/test_api_phase2.py |
| `test_T4_normal_question_creates_no_handover_ticket` | T4-a | tests/test_api_phase2.py |
| `test_A11_ticket_creation_failure_returns_apology_and_ticket_offer` | A11-a | tests/test_api_phase2.py |
| `test_A11_help_center_failure_returns_clear_apology_without_crash` | A11-a | tests/test_api_phase2.py |
| `test_A12_login_and_chat_logs_have_customer_id_and_never_token` | A12-a | tests/test_api_phase2.py |
| `test_G15_chat_rate_limit_returns_429_and_logs_rate_limited` | G15-a | tests/test_api_phase2.py |
| `test_G16_login_locks_after_five_wrong_attempts_with_429` | G16-a | tests/test_api_phase2.py |
| `test_G3_blocked_message_returns_blocked_reply_with_200` | G3-a | tests/test_api_phase2.py |
| `test_G4_three_blocked_messages_create_chat_flagged_ticket_via_api` | G4-a | tests/test_api_phase2.py |

Total: 24 customer-agent tests + 21 API tests = 45 new tests (minimum required: 10 for customer agent and backend; Phase 1's 174 tests must still pass).

## 7. Risks
- `create_app()` with no arguments is used by Phase 1 tests; all new dependencies must be lazy and must not require `.env`/network at app creation.
- Middleware adaptation: Phase 1 middleware classes log without `customer_id`; customer-specific runtime/input/leak guard middleware must add `customer_id` from `runtime.context` and never change Phase 1 behavior/tests.
- `FakeChatModel` scripts are consumed across requests; API tests must script exactly the model calls expected and use fresh model/store/desk/log per test (or per app) to avoid cross-test state.
- Shared checkpointer/agent per app: `customer_id:chat_id` thread IDs isolate memory; tracker counts per thread and persists per app; tests should not share an app across unrelated cases.
- Rate-limit windows use monotonic clock in memory per app; G16 lock expiry is time-based and hard to wait in tests, so unit tests verify lock after 5 failures and cross-customer independence; actual expiry uses 10 minutes.
- CORS: `frontend_origin` arg wins over env; allowed origins split on commas; no origin allowed when empty (same-origin Phase 1 page still works without CORS).
- Pinecone namespace/index name for `HelpSearch` comes from env; tests set a fixture so fake Pinecone index is found (`test-help` / `test-ns`); `build_index` creates the fake index and HelpSearch queries it.
- Minimal ticket desk in Feature 5 is in-memory only; default API process loses tickets on restart until Feature 6 adds SQLite. The spec and tasks record this boundary so Feature 6 extends rather than surprises.
- Refund threshold is in Python code; tests use actual data (C-101 QB-1001 F-102 damaged = 520 paid; G-201 damaged = 2350 ticket; C-102 QB-1002 G-203 damaged = 1020 ticket) plus monkeypatched boundary amounts 1000/1001.
- Tool error handling: `wrap_tool_call` must catch exceptions and return the same schema-friendly error message the model expects, while never exposing raw exception text; `search_help` returns its dict error rather than raising, so runtime logging should treat a non-null `error` as a failed tool call (`ok: false`).
- Ticket footer T9 may duplicate if the model already wrote the phrase; append only when the reply does not already end with `Our team replies within 24 hours.` and includes ticket ID/status.
- No commit/push until the user approves each step; specs/plan/tasks committed before implementation per AGENTS.md.
