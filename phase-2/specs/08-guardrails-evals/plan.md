# Plan: Guardrails and evals

1. Audit existing Phase 1 and Phase 2 guardrail coverage and identify missing Feature 8 behavior.
2. Add or correct focused tests for G13-G18 and E1-E3.
3. Implement any missing guardrail behavior using ordinary Python or existing middleware rather than prompt-only checks.
4. Add `evals/run_phase2.py` with E1 embedding/search, E2 real-assistant handover and E3 backend attack checks.
5. Make real eval failures for missing configuration explicit and keep unit tests fully offline.
6. Run targeted tests, the full test suite and the eval command when credentials/services are available.
7. Write `evals/results_phase2.md` and `logs/evals_phase2.jsonl` when a real run is performed.

## Risks
- Real providers and cloud services vary; tests must use fakes and never require keys.
- Eval cases may expose private customer data; reports store only permitted reply excerpts.
- Existing Phase 1 behavior must remain intact.
