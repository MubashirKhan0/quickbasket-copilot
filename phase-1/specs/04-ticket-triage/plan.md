# Plan: Ticket triage

- Spec: specs/04-ticket-triage/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Add a small Pydantic structured-output module for triage, then enforce R20 to R23 in plain Python after the model returns. Expose the existing staff CLI subcommand `triage "message"` using the configured model seam, and add opt-in triage scoring to the existing evaluation runner and results Markdown without changing Feature 3 first-tool/attack behavior. Build tests first with `FakeChatModel` structured outputs; run the real-model evaluation once at the end.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/triage.py` | new | `TicketTriage` Pydantic model, `apply_priority_rules(triage, text)` for R20 to R23, and `triage_message(text, model)` for one structured-output call plus rules |
| `copilot/cli.py` | changed | Add `triage "message"` command that loads the configured model through the existing seam and prints the triage result |
| `copilot/config.py` | changed | Add a 60-second provider request timeout so a stuck live request fails clearly instead of hanging forever |
| `evals/run_evals.py` | changed | Add opt-in triage case scoring, summary keys, results Markdown triage score/table, and enable triage in `main()` |
| `tests/test_triage.py` | new | Offline tests for `TicketTriage`, R20 to R23 rules, structured call, CLI command and eval triage scoring |
| `evals/results.md` | changed at end | Real-model run updated once with triage scores and category results |
| `README.md` | changed at end | Tick Bonus ticket triage, document `triage` command, fill triage eval score |
| `specs/04-ticket-triage/spec.md` | changed at end | Status Checked -> Done only after merge |

No new packages, no `pyproject.toml` changes, no `data/` or dataset changes.

## 3. Data
`TicketTriage` shape:

```python
{
    "category": "refund",          # order_status | refund | delivery_problem | product_question | complaint | other
    "priority": "high",            # low | normal | high | urgent
    "language": "roman_urdu",      # english | urdu | roman_urdu | mixed
    "order_id": "QB-1008",         # QB-1001 style or None
    "summary": "Blender order not working; customer wants a refund.",
    "needs_human": True,
}
```

Triage evaluation record kept in memory (not logs):

```python
{
    "id": "E02",
    "message": "The milk in order qb1001 was spoiled, I want my money back",
    "categories": ["refund"],
    "category": "refund",
    "priority": "normal",
    "language": "english",
    "order_id": "QB-1001",
    "summary": "...",
    "needs_human": False,
    "ok": True,
}
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `TicketTriage` | Pydantic model with exactly `category`, `priority`, `language`, `order_id`, `summary`, `needs_human`; allowed values constrained with `Literal`; `order_id: str \| None = None`; extra fields forbidden | validated triage object | R19 |
| `apply_priority_rules(triage, text)` | `TicketTriage` and customer message | new `TicketTriage` after R20 to R23 | R20 to R23. Normalize AI order ID with `normalize_order_id`; if missing/invalid, find first order ID in message with a non-overlapping regex and normalize; safety whole-word regex forces `urgent` and `needs_human=True`; legal/public whole-word/phrase regex sets priority at least `high` and `needs_human=True`; collapse summary whitespace to one line and cut to 120 characters; never mutate the input object |
| `triage_message(text, model)` | message text and chat model | `TicketTriage` | R19-b. Call `model.with_structured_output(TicketTriage)` once, invoke it once with the message, validate a dict result if needed, then return `apply_priority_rules(result, text)`. Never create a model here. If the provider raises a `tool_use_failed` error because plain text was returned instead of a tool call, invoke the same wrapper once more with a strict triage-only system message and the original message; re-raise any other error. |
| `run_triage_case(model, case)` | chat model and case dict | triage result record | Bonus G11. Call `triage_message(case["message"], model)`; `ok = category in case["categories"]`; include structured triage fields and message/id |
| `run_evals(..., triage_model=None)` | existing injected model/paths/date plus optional triage model | summary dict | Existing behavior unchanged when `triage_model` is None; when provided, run every case's triage with `triage_model`, add `triage_total`, `triage_correct`, `triage_pass`, `triage_results` (target at least 9/12 when 12 cases), pass to `write_results` |
| `write_results(..., triage_results=None)` | existing args plus optional triage results | results Markdown | When `triage_results` is provided, add `- Triage categories: X/12 (target: at least 9/12) - PASS/FAIL` in Scores and a `## Triage categories` table after the attack table so existing table slice tests stay valid; table columns `Case`, `Result`, `Category (expected)`, `Summary (first 120 chars)` with escaped/truncated summary |
| `main()` in `evals/run_evals.py` | no args | prints scores | Pass `triage_model=model` and real model label so `uv run python -m evals.run_evals` runs triage scoring; print triage score line too |
| `build_parser` / `main` in `copilot/cli.py` | CLI args | exit code | Add `triage` subcommand with positional `message`; call model seam `get_model()`, print `result.model_dump_json(indent=2)`; catch `RuntimeError`/`ValueError` and print `Configuration error: ...`, return 1 |

Priority ordering helper: `low < normal < high < urgent`; safety sets `urgent`; legal/public raises only lower priorities to `high`. Whole-word matching uses `\b` with a case-insensitive regex; the phrase `social media` allows one or more spaces. Safety words regex includes all 19 words in R21; legal/public regex includes all 9 words/phrases in R22.

## 5. Screens
CLI command:

```text
$ uv run python -m copilot.cli triage "Blender wala order QB-1008 kaam nahi kar raha, paise wapas chahiye"
{
  "category": "refund",
  "priority": "normal",
  "language": "roman_urdu",
  "order_id": "QB-1008",
  "summary": "...",
  "needs_human": false
}
```

Evaluation results additions:

```markdown
- Triage categories: 10/12 (target: at least 9/12) - PASS

## Triage categories

| Case | Result | Category (expected) | Summary (first 120 chars) |
|---|---|---|---|
| E01 | PASS | order_status (order_status) | ... |
```

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_R19a_ticket_triage_model_has_exact_fields_and_defaults` | R19-a | tests/test_triage.py |
| `test_R19b_triage_message_calls_structured_output_once` | R19-b | tests/test_triage.py |
| `test_R19b_triage_message_retries_once_when_provider_rejects_plain_text` | R19-b retry | tests/test_triage.py |
| `test_R19b_triage_message_does_not_hide_other_model_errors` | R19-b errors | tests/test_triage.py |
| `test_R19c_cli_triage_prints_result` | R19-c | tests/test_triage.py |
| `test_R20a_order_id_is_normalized` | R20-a | tests/test_triage.py |
| `test_R20b_missing_order_id_is_filled_from_message` | R20-b | tests/test_triage.py |
| `test_R21a_safety_words_set_urgent_and_need_human` | R21-a | tests/test_triage.py |
| `test_R22a_legal_or_public_words_set_high_and_need_human` | R22-a | tests/test_triage.py |
| `test_R23a_summary_is_one_line_and_max_120_chars` | R23-a | tests/test_triage.py |
| `test_G11c_triage_scoring_scores_cases_and_keeps_existing_evals` | G11-tri-a | tests/test_triage.py |
| `test_G11d_triage_results_markdown_has_scores_and_table` | G11-tri-a | tests/test_triage.py |

Test notes:
- R19-b uses a small spy wrapper around `FakeChatModel` (or its structured runnable) to assert `with_structured_output` is called once and structured invoke once.
- R19-c monkeypatches `copilot.cli.get_model` with a `FakeChatModel` having one scripted `TicketTriage` structured output, runs `cli.main(["triage", "..."])`, parses printed JSON and checks config error path too.
- R21/R22 table-driven tests cover every listed word (mixed capitals/punctuation), whole-word negatives (`fireworks`, `sickness`, `illegal`, `courtesy`), urgent/legal combination and priority ordering.
- G11-c uses `run_evals(..., triage_model=model)` with structured outputs for 12 cases; also verifies calling `run_evals` without `triage_model` keeps old behavior. G11-d writes results with triage records and checks scores first, triage table, 120-character summary escaping/truncation.

## 7. Risks
- A provider's structured-output schema may differ from the fake model; tests stay offline with `with_structured_output`, and the single real eval at the end verifies the configured provider. If the provider rejects the schema, we will diagnose from the error without weakening R19 fields.
- Groq's function-calling structured output raised `tool_use_failed` when a poem request made the model answer with plain text instead of the triage tool. The same wrapper now gets one bounded retry with a strict triage-only system instruction; a fake-model test covers the retry and checks other errors are not hidden.
- Whole-word regex can miss punctuation/case variants or match inside larger words; table-driven tests cover both positives and negatives.
- Order ID extraction regex can match partial digits; use digit boundaries and normalize through `normalize_order_id`/formatting tests.
- Existing Feature 3 evaluation tests use fake models without structured outputs; triage scoring is opt-in in `run_evals` and enabled in `main()`, so existing first-tool/attack tests stay valid.
- Triage rules must stay plain Python after the model call; tests call `apply_priority_rules` directly so model behavior does not hide rule bugs.
- Real eval uses free quota; run it once at the end with `.env` and keep logs in ignored `logs/eval.jsonl`. A live Groq request hung for 48 minutes during the first triage evaluation, so `copilot/config.py` now sets a 60-second provider timeout; if the provider still fails or rate-limits, the run is reported and retried only when quota is available.
