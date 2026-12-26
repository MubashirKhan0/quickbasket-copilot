# Tasks: Customer web chat

- Plan: phase-2/specs/07-customer-web-chat/plan.md

> Each task takes 30 minutes or less. Write tests before code. Tick [x] only when the check passes.

- [x] 1 (Spec review): Review spec/plan/tasks against Phase 2 brief W1-W8 and current API contract; fix any gaps; set spec status to `Checked`; commit docs before code | Files: `phase-2/specs/07-customer-web-chat/{spec.md,plan.md,tasks.md}` | Done when: docs are reviewed and committed on `phase-2`.
- [ ] 2 (W1-W8 structure/tests): Write failing offline tests for `/web/` serving, required controls/text, existing API endpoint references, safe DOM/no secrets/no external resources, mobile viewport/CSS and Phase 1 root unchanged | Files: `tests/test_web.py` | Done when: tests exist and fail before implementation.
- [ ] 3 (W1, W2, W7): Build `web/index.html`, `web/styles.css` and login/chat/new-chat/logout app logic with in-memory token, busy state, typing note and safe errors; serve `web/` at `/web` from `copilot/api.py` | Files: `web/index.html`, `web/styles.css`, `web/app.js`, `copilot/api.py` | Done when: serving, controls, W1/W2/W7 static and API tests pass and `/` staff page still works.
- [ ] 4 (W3, W4, W5, W6): Add sources under assistant answers, ticket number/status display, My tickets view, Talk to a person button flow and session-expiry/error handling | Files: `web/index.html`, `web/styles.css`, `web/app.js`, `tests/test_web.py` | Done when: W3/W4/W5/W6 static/behavior checks pass.
- [ ] 5 (W8 verification + full suite): Verify no secrets/external resources/unsafe DOM, mobile styles and local-only assets; run `uv run pytest -q`; tick tasks; commit Feature 7 code | Files: `web/*`, `copilot/api.py`, `tests/test_web.py`, `phase-2/specs/07-customer-web-chat/*` | Done when: full suite is green and Feature 7 is committed on `phase-2`.
- [ ] Last: after merge, set the spec status to Done | Done when: feature branch is merged and spec status is Done.
