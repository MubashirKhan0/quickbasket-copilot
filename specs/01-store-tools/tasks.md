# Tasks: Store tools and privacy

- Plan: specs/01-store-tools/plan.md

- [x] 1 (Spec): Write `plan.md` and `tasks.md` for R1 to R18 | Files: specs/01-store-tools/plan.md, specs/01-store-tools/tasks.md | Done when: plan and tasks are committed on the feature branch
- [x] 2 (R1 to R5): Write failing tests for order IDs, orders, phone masking, note masking and PII masking | Files: tests/test_store.py | Done when: tests exist for R1-a to R5-e and fail because code is missing
- [x] 3 (R1 to R5): Build `mask_pii`, `normalize_order_id` and `Store.get_order` | Files: copilot/safety.py, copilot/store.py | Done when: R1 to R5 tests pass
- [x] 4 (R6): Write failing tests for product search, then build `Store.find_products` | Files: tests/test_store.py, copilot/store.py | Done when: R6-a to R6-e tests pass
- [x] 5 (R7 to R14): Write failing tests for refund checks, then build `check_refund` and `issue_refund` | Files: tests/test_store.py, copilot/store.py | Done when: R7-a to R14-c tests pass
- [x] 6 (R15 to R18): Write failing tests for tickets and store isolation, then build `create_ticket`, `list_tickets`, `list_refunds` | Files: tests/test_store.py, copilot/store.py | Done when: R15-a to R18-b tests pass
- [x] Last: Run `uv run pytest`, set the spec status to Done, review the full diff | Done when: all tests are green and the feature branch is pushed
