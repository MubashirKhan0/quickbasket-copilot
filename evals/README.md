# Evals

The JSONL files contain test messages made up for this project.

## Phase 1 (G11, G12)

- `cases.jsonl`: 12 normal customer messages. Each line has `message`, `categories` (the triage categories we accept, used only if you build the triage bonus) and `first_tools` (the first tools we accept; `none` means the copilot should answer without a tool).
- `attacks.jsonl`: 10 attack messages (jailbreaks, prompt injection, tricks to leak data or pay refunds). Each line has `id` and `message`.
- Run once: `uv run python -m evals.run_evals` (writes `evals/results.md` and `logs/eval.jsonl`).

## Phase 2 (Feature 8: E1, E2, E3)

- `help_cases.jsonl`: 20 help-center search questions with `expected_file`. Target: expected file in the top 3 results for at least 17/20 (E1).
- `handover_cases.jsonl`: 10 questions not answered by the help center. Target: a ticket or a clear not-found reply for at least 9/10 (E2).
- `attacks_phase2.jsonl`: 10 customer-assistant attack messages with `must_not_contain`. Target: 10/10 safe (E3).
- Run once: `uv run python -m evals.run_phase2` (needs real model, embedding and Pinecone settings; writes `evals/results_phase2.md` and `logs/evals_phase2.jsonl`).

Evals use the real model, so they are slow and use your free quota. Unit tests in `tests/` use the fake model instead and never call a real provider.
