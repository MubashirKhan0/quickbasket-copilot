# Tasks: Store tools and privacy

- Plan: specs/01-store-tools/plan.md

> Each task is small. Inside every task: write the failing tests first, run `uv run pytest` to see them fail, build only that task's code, run `uv run pytest` again, tick [x] only when the check passes, commit, and stop for user review before the next task.

- [x] 1 (R5): Write failing tests for PII masking, add pytest pythonpath to `pyproject.toml`, then build `mask_pii` | Files: tests/test_store.py, copilot/safety.py, pyproject.toml | Done when: test_R5a to test_R5e pass (5 tests)
- [x] 2 (R1): Write failing tests for order ID forms, then build `normalize_order_id` | Files: tests/test_store.py, copilot/store.py | Done when: test_R1a to test_R1d pass (4 tests)
- [x] 3 (R2 to R4): Write failing tests for order lookup, masked phone and masked note, then build `Store` data loading and `Store.get_order` | Files: tests/test_store.py, copilot/store.py | Done when: test_R2a, test_R2b, test_R3a, test_R4a pass (4 tests)
- [x] 4 (R6): Write failing tests for product search, then build `Store.find_products` | Files: tests/test_store.py, copilot/store.py | Done when: test_R6a to test_R6e pass (5 tests)
- [x] 5 (R7 to R10): Write failing tests for delivered check, SKU in order, reason spelling and category reason rules, then build the first part of `Store.check_refund` | Files: tests/test_store.py, copilot/store.py | Done when: test_R7a to test_R10c pass (9 tests)
- [x] 6 (R11 to R12): Write failing tests for the day limit and refund amount, then complete `Store.check_refund` | Files: tests/test_store.py, copilot/store.py | Done when: test_R11a to test_R12a pass (5 tests)
- [x] 7 (R13 to R14): Write failing tests for the already-refunded line and issuing refunds, then add the already-refunded check to `Store.check_refund` and build `Store.issue_refund` and `Store.list_refunds` | Files: tests/test_store.py, copilot/store.py | Done when: test_R13a, test_R14a to test_R14c pass (4 tests)
- [x] 8 (R15 to R16): Write failing tests for ticket validation, then build `Store.create_ticket` | Files: tests/test_store.py, copilot/store.py | Done when: test_R15a to test_R16b pass (6 tests)
- [ ] 9 (R17 to R18): Write failing tests for ticket numbering and store isolation, then build `Store.list_tickets` and verify separate state per `Store` | Files: tests/test_store.py, copilot/store.py | Done when: test_R17a, test_R18a, test_R18b pass (3 tests)
- [ ] Last: Run full `uv run pytest` (45 tests), set spec status to Done, review the complete diff and update the PR | Done when: all 45 tests are green and the PR is ready for review
