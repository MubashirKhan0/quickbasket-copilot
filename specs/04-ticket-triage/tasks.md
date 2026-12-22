Tasks: Ticket triage
- Spec: specs/04-ticket-triage/spec.md
- Plan: specs/04-ticket-triage/plan.md
1. Triage model and Python rules (R19–R23)
- [x] Add failing tests in tests/test_triage.py for TicketTriage fields/defaults, order ID normalization and fallback, safety words, legal/public words, priority ordering and summary one-line/120-character limit.
- [x] Add copilot/triage.py with TicketTriage and apply_priority_rules(triage, text).
2. Structured triage call and CLI command (R19)
- [x] Add failing tests for triage_message calling with_structured_output once and CLI triage printing the result plus config error handling.
- [x] Add triage_message(text, model) and the triage CLI subcommand in copilot/cli.py.
3. Triage evaluation scoring (G11 bonus)
- [x] Add failing tests for opt-in triage case scoring and triage Markdown scores/table without breaking existing eval tests.
- [x] Add run_triage_case and opt-in triage scoring in evals/run_evals.py; enable it in main().
4. Full verification and completion
- [x] Run the complete test suite and fix regressions.
- [x] Run the real-model evaluation once with configured credentials; save triage scores and category results to evals/results.md.
- [ ] Update README.md (tick bonus, document triage command and eval scores) and mark completed tasks accurately; set spec Done only after merge.
- [x] Review git diff, verify working tree and prepared Feature 4 pull request.
