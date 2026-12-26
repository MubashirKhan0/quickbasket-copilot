# Plan: Support chat agent and logs

- Spec: specs/02-agent-logs/spec.md

## 1. Approach

Build Feature 2 in small tasks, tests first. `copilot/logs.py` writes one safe JSON line per event (masking PII recursively, redacting secret-like fields, atomic append, clear write errors) and reads the log for exact summary counts and readable recent lines. `tests/fakes.py` adds a scripted offline chat model that works with `create_agent`, tool calls and structured output.

`copilot/agent.py` builds the agent with LangChain 1.x `create_agent`, the five contract tools, a system prompt made from `data/policies.md` plus the R25/R30/R33/R34 behaviour rules, and a small custom middleware that logs messages and tool calls, catches tool errors (R28, R34), and enforces the "check_refund first" guard before `issue_refund` (R33). `copilot/cli.py` provides the staff terminal chat (with tool-step display, `new`, `exit`) and the log summary/recent-lines views. Guardrails G1-G10 and evals remain for Feature 3; the log format, log events and tool error handling are ready for Feature 3 to plug in.

## 2. Files

| File | New or changed | What it does |
|---|---|---|
| copilot/logs.py | new | `log_event`, `summarize_logs`, recursive PII/secret sanitising, atomic append, safe formatting helpers for CLI |
| copilot/agent.py | new | `TOOL_NAMES`, `build_agent`, five store tools, system prompt with policies, logging/tool-error/refund-gate middleware |
| copilot/cli.py | new | `chat`, `logs`, `logs --last N` commands with testable helpers |
| copilot/config.py | changed | small validation so invalid `REQUESTS_PER_MINUTE` / provider / model errors name the setting and never show secrets |
| tests/fakes.py | new | scripted offline `FakeChatModel` for text, tool calls and structured output |
| tests/test_setup.py | new | S6, S7, R29-b, R29-c, R40-a tests |
| tests/test_agent.py | new | R24 to R35 agent and CLI chat tests |
| tests/test_logs.py | new | L1 to L8, R36 to R39 log tests |
| README.md | changed | short Feature 2 setup, environment variable and terminal command notes |
| specs/02-agent-logs/plan.md | new | this plan |
| specs/02-agent-logs/tasks.md | new | small tasks with tests-first checks |

No new packages and no changes to `pyproject.toml` are needed (LangChain 1.7, LangGraph, Pydantic and pytest are already installed). No changes to `data/`.

## 3. Data

```python
# tests/fakes.py: scripted replies per FakeChatModel instance (no global state)
{
    "script": [
        {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
        {"text": "Order QB-1001 is delivered."},
    ],
    "received_messages": [[...], [...]],   # copy of every message list sent to _generate
}

# copilot/logs.py: one JSON line in logs/copilot.jsonl
{
    "time": "2026-12-21T14:05:09",
    "level": "INFO",
    "event": "tool_call",
    "thread_id": "9f2c...",
    "tool": "get_order",
    "args": {"order_id": "QB-1001"},
    "ok": True,
    "ms": 3,
}

# Agent middleware state kept per built agent (closure, not module-level)
{
    "eligible_checks": {  # (thread_id, order_id, sku, canonical_reason) -> amount
        ("9f2c...", "QB-1003", "E-401", "damaged"): 6500
    }
}
```

Log summary shape (exact keys):
```python
{
    "messages_in": 0, "messages_out": 0, "tool_calls": 0, "tool_errors": 0,
    "blocked": 0, "refunds_approved": 0, "refunds_rejected": 0, "errors": 0,
}
```

## 4. Functions

| Function | Input | Output | Rules |
|---|---|---|---|
| `log_event(path, event, level="INFO", **fields)` | log path, event name, level, extra fields | sanitised record dict after one line is written; raises `LogWriteError` on write failure | L1 to L6, R35 to R38 |
| `summarize_logs(path)` | log path | dict with the 8 exact counts; all zeros if missing | L7, R39 |
| `format_event(record)` / `format_summary(summary)` | valid event dict / summary dict | readable terminal text, freshly sanitised and capped | L8, R39 |
| `read_log_events(path)` | log path | list of valid parsed event dicts, skipping blank/malformed lines | L7, L8, R39 |
| `safe_log_event(path, event, level="INFO", **fields)` | same as `log_event` | record or `None`; on write failure prints a short warning to stderr without PII/secrets | R37 |
| `TOOL_NAMES` | none | `["get_order", "find_products", "check_refund", "issue_refund", "create_ticket"]` | R24 |
| `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")` | passed model, store, optional checkpointer, log path | LangChain `create_agent` graph with 5 tools, policies/instructions, logging/error/refund-gate middleware; default `InMemorySaver` checkpointer | R24 to R35, R37 |
| `get_order(order_id)` tool | order ID text | JSON text: order (masked), not-found result, or validation error | R24, R32, R1 to R4 |
| `find_products(query)` tool | search text | JSON text: up to 5 products or validation error | R24, R32, R6 |
| `check_refund(order_id, sku, reason)` tool | order ID, SKU, reason | JSON text with eligible, amount, message; records eligible checks per thread | R24, R32, R33, R7 to R13 |
| `issue_refund(order_id, sku, reason)` tool | order ID, SKU, reason | JSON text with refund_id and amount, or error; blocked unless matching eligible check exists for this thread | R24, R32, R33, R14 |
| `create_ticket(summary, category, priority, order_id=None)` tool | ticket fields | JSON text with ticket_id or error; failure never claims a ticket | R24, R32, R34, R15 to R17 |
| `main(argv=None)` | CLI args | runs `chat`, `logs`, `logs --last N` | R27, L8 |
| `run_chat(model, store, log_path, input_fn, output_fn)` | testable chat loop inputs | shows tool steps then final replies; `new` starts new thread id, `exit` stops, empty input ignored | R26, R27, R30, R31 |
| `run_logs(path, last=None, output_fn=print)` | log path, optional last N | prints summary or last N readable valid lines; clear message when file missing | L8, R39 |
| `FakeChatModel(script)` | list of scripted text/tool-call/structured replies | offline BaseChatModel usable with `create_agent`, `bind_tools` and `with_structured_output` | S6 |
| `get_model()` / `store_today()` | environment settings | existing settings contract with clearer validation errors naming the setting, never secrets | R29, R40 |

Tool results are returned to the model as compact JSON text. Invalid or empty tool inputs return a JSON validation error and are logged with `ok` false; no store mutation happens. A valid lookup that finds nothing (unknown order, empty product result) is logged with `ok` true. `issue_refund` and `create_ticket` errors return `ok` false in both the tool log and summary. Middleware reads `thread_id` from the Agent's runnable config (`configurable.thread_id`); the CLI always creates a unique non-empty id per chat (uuid4 hex).

System prompt content:
- exact policies text from `data/policies.md` (R25-a),
- behaviour rules: tools for every order/product/refund fact, never invent data, check refund before promising, reply in customer's language (English, Urdu or Roman Urdu), stay on QuickBasket topics, create a ticket when unsolved, never claim refund/ticket success unless the tool confirmed it, and staff-operated workflow wording (copilot prepares a reply for staff; it does not message customers directly) (R25-b, R30, R33, R34).

Middleware order in Feature 2 (one custom `AgentRuntimeMiddleware`):
- `before_agent`: log `message_in` (actor `staff`, masked text, original `chars`, thread id).
- `after_agent`: log `message_out` (actor `assistant`, masked text, thread id).
- `wrap_tool_call`: validate `issue_refund` pre-check gate from per-agent eligible-checks; run tool inside try/except with timer; on exception return a safe error ToolMessage that tells the model to apologise and offer a ticket (R28) or report ticket creation failed (R34); after result, inspect JSON for `ok: false` or error status, record eligible `check_refund` successes, log `tool_call` with masked args, `ok` and `ms`.
Feature 3 will wrap this middleware with guardrails (G1-G9) and reuse the same log events/format without changing this contract.

## 5. Screens

Terminal only, no GUI.

Staff chat (`uv run python -m copilot.cli chat`):

```
QuickBasket staff chat. Type 'new' for a new chat, 'exit' to stop.
Staff: Where is order QB-1001?
  [tool] get_order
Copilot: Order QB-1001 was delivered on 2026-12-20.
Staff: new
Started a new chat.
Staff: exit
```

- Tool activity shows only the tool name before the final reply; the reply prints once at the end, never word by word.
- Empty input is ignored; `new`/`exit` are trimmed and case-insensitive.
- A logging failure shows a short stderr warning and the chat continues.

Logs views:
- `uv run python -m copilot.cli logs` prints the eight summary counts in readable lines.
- `uv run python -m copilot.cli logs --last 20` prints the last 20 valid events (time, level, event, thread and key fields) with masking applied again.
- Missing log file prints a clear "No log file found yet." message and exits cleanly.

## 6. Test plan

All tests use `tests/fakes.py` and temporary `tmp_path` log files; no test calls a real model or needs `.env`.

| Test name | Checks criterion | Test file |
|---|---|---|
| test_R24a_exactly_five_tools_with_descriptions | R24-a | tests/test_agent.py |
| test_R24b_get_order_tool_returns_masked_order | R24-b | tests/test_agent.py |
| test_R24c_find_products_tool_returns_matching_product | R24-c | tests/test_agent.py |
| test_R24d_check_refund_tool_returns_eligibility_and_amount | R24-d | tests/test_agent.py |
| test_R24e_issue_refund_tool_records_refund | R24-e | tests/test_agent.py |
| test_R24f_create_ticket_tool_returns_ticket_number | R24-f | tests/test_agent.py |
| test_R25a_instructions_include_store_policies | R25-a | tests/test_agent.py |
| test_R25b_instructions_include_behaviour_rules | R25-b | tests/test_agent.py |
| test_R26a_same_chat_keeps_earlier_messages | R26-a | tests/test_agent.py |
| test_R26b_different_chat_has_no_earlier_messages | R26-b | tests/test_agent.py |
| test_R26c_separate_agents_do_not_share_history | R26-c | tests/test_agent.py |
| test_R27a_tool_activity_shown_before_final_reply | R27-a | tests/test_agent.py |
| test_R27b_new_starts_fresh_chat | R27-b | tests/test_agent.py |
| test_R27c_exit_stops_chat_without_model_call | R27-c | tests/test_agent.py |
| test_R28a_tool_error_is_caught_and_logged | R28-a | tests/test_agent.py |
| test_R28b_chat_continues_after_tool_error | R28-b | tests/test_agent.py |
| test_R29a_agent_uses_passed_fake_model | R29-a | tests/test_agent.py |
| test_R29b_settings_supply_provider_model_and_key | R29-b | tests/test_setup.py |
| test_R29c_missing_model_setting_raises_clear_error | R29-c | tests/test_setup.py |
| test_R30a_chat_is_staff_operated_context_and_reply | R30-a | tests/test_agent.py |
| test_R31a_chat_id_is_unique_and_shared_across_logs | R31-a | tests/test_agent.py |
| test_R31b_new_chat_gets_new_id_and_no_history | R31-b | tests/test_agent.py |
| test_R32a_invalid_tool_input_returns_validation_result_without_mutation | R32-a | tests/test_agent.py |
| test_R33a_issue_refund_requires_eligible_check_first | R33-a | tests/test_agent.py |
| test_R33b_refused_refund_is_not_claimed_and_logged_false | R33-b | tests/test_agent.py |
| test_R34a_ticket_failure_is_reported_and_chat_continues | R34-a | tests/test_agent.py |
| test_R35a_message_logs_include_correct_actor | R35-a | tests/test_agent.py |
| test_R36a_nested_pii_and_secret_values_are_masked | R36-a | tests/test_logs.py |
| test_R37a_log_write_failure_is_not_reported_as_success | R37-a | tests/test_logs.py |
| test_R38a_concurrent_log_writes_keep_json_lines_intact | R38-a | tests/test_logs.py |
| test_R39a_recent_lines_skip_invalid_records_and_mask_data | R39-a | tests/test_logs.py |
| test_R40a_config_errors_name_setting_without_secret | R40-a | tests/test_setup.py |
| test_L1a_log_creates_folder_and_valid_json | L1-a | tests/test_logs.py |
| test_L1b_two_events_append_two_lines_and_return_records | L1-b | tests/test_logs.py |
| test_L2a_line_has_iso_time_default_level_and_event | L2-a | tests/test_logs.py |
| test_L2b_line_includes_thread_id | L2-b | tests/test_logs.py |
| test_L3a_message_in_is_logged_masked_with_chars | L3-a | tests/test_logs.py |
| test_L3b_message_out_is_logged_masked | L3-b | tests/test_logs.py |
| test_L3c_tool_call_logs_name_masked_args_ok_and_ms | L3-c | tests/test_logs.py |
| test_L3d_supported_events_use_required_levels_and_fields | L3-d | tests/test_logs.py |
| test_L4a_all_pii_is_masked_in_nested_values | L4-a | tests/test_logs.py |
| test_L4b_message_text_is_capped_at_500_and_blocked_at_200 | L4-b | tests/test_logs.py |
| test_L4c_secret_values_never_appear_in_log | L4-c | tests/test_logs.py |
| test_L5a_successful_tool_call_logs_ok_true_and_ms | L5-a | tests/test_logs.py |
| test_L5b_failed_tool_call_logs_ok_false_and_counts_error | L5-b | tests/test_logs.py |
| test_L6a_approval_events_logged_and_counted | L6-a | tests/test_logs.py |
| test_L7a_summary_counts_all_event_types | L7-a | tests/test_logs.py |
| test_L7b_missing_log_file_summary_is_zeros | L7-b | tests/test_logs.py |
| test_L7c_summary_ignores_other_tools_and_unknown_decisions | L7-c | tests/test_logs.py |
| test_L7d_summary_skips_blank_and_malformed_lines | L7-d | tests/test_logs.py |
| test_L8a_summary_command_prints_readable_counts | L8-a | tests/test_logs.py |
| test_L8b_last_20_command_shows_last_20_masked_lines | L8-b | tests/test_logs.py |
| test_L8c_missing_log_file_commands_explain_clearly | L8-c | tests/test_logs.py |
| test_S6a_fake_model_returns_scripted_text_and_records_messages | S6-a | tests/test_setup.py |
| test_S6b_fake_model_calls_tool_inside_agent | S6-b | tests/test_setup.py |
| test_S6c_fake_model_returns_scripted_structured_output | S6-c | tests/test_setup.py |
| test_S7a_supplied_data_loads_25_orders_and_20_products | S7-a | tests/test_setup.py |
| test_S7b_fake_model_runs_real_store_tool_in_agent | S7-b | tests/test_setup.py |
| test_S7c_settings_are_read_from_environment | S7-c | tests/test_setup.py |

Total: 59 tests for 59 acceptance criteria.

Notes:
- R24-e scripts `check_refund` first (eligible) and then `issue_refund` for the same line, because the R33 gate blocks an issue without an eligible check.
- R40-a covers a missing required setting, an invalid provider/model identifier and a missing API key; every error names the setting and never includes the secret value.
- Recent-lines views count valid parsed events, not damaged or blank physical lines (R39, L8-b).

## 7. Risks

- **Middleware API details:** `create_agent` middleware hooks (`before_agent`, `after_agent`, `wrap_tool_call`) and `ToolRuntime` must match LangChain 1.7.0. Verify signatures with a tiny fake-model spike while writing the first agent tests; do not use legacy APIs.
- **Tool error catching:** Pydantic argument validation errors are handled before `wrap_tool_call` by LangGraph and already become error ToolMessages; our wrapper must catch execution exceptions from tools and log both validation and execution failures with `ok` false.
- **R33 gate:** tracking eligible checks per built agent and thread prevents `issue_refund` without a prior eligible `check_refund`; normalize order ID, SKU and reason before keying so accepted spellings match. New chat gets a new thread id (old check keys do not leak). Feature 3 approval middleware must sit so it wraps the same tool call path.
- **Middleware order/logging:** log `message_in` once per user message, not on every model/tool loop step; log `message_out` once for the final assistant reply. Avoid double logging when tests invoke tools directly.
- **Log safety:** sanitise before truncating so a masked placeholder is never cut; redact secret-like keys before JSON serialisation; keep dictionary keys unmasked; copying input structures so logging never mutates caller data.
- **Concurrent writes:** use a process lock plus a single `os.write` in append mode so two threads cannot interleave partial JSON lines; test 20+ parallel writes.
- **Log write failure:** `log_event` raises a safe `LogWriteError` (never returns a record or prints secrets); agent/CLI use `safe_log_event` to show a concise warning and continue the chat.
- **CLI streaming:** use LangGraph streaming updates to print only tool names while working, collect the final AI text and print it once at the end. Never print raw tool results or partial model chunks.
- **Fake model:** subclass `BaseChatModel` correctly (`_generate`, `_llm_type`, `bind_tools`, `with_structured_output`), copy recorded messages so history checks are accurate, and raise a clear test error if the script runs out.
- **No real model in tests:** config tests monkeypatch provider constructors or invalid settings paths; every other test passes `FakeChatModel`. Keep `.env` untouched and never log API keys.
- **Summary and recent lines:** parse defensively so blank/malformed lines are skipped; re-sanitise records before CLI display so even a hand-written unmasked test log is safe.
