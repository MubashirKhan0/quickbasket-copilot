Tasks: Frontend
- Spec: specs/06-frontend/spec.md
- Plan: specs/06-frontend/plan.md
1. Serve static files from the existing API
- [x] Add failing tests: `GET /` returns the staff page, assets return 200, unknown path returns 404.
- [x] Mount `copilot/static` at `/` after API routes in `copilot/api.py` with a module-relative path.
- [x] Tests pass and `/health` still works.

2. Build the staff page (chat, triage, logs)
- [x] Add failing tests for required element IDs, no external resources and no secrets in static files.
- [x] Add `index.html`, `styles.css` and `app.js` with chat, triage and logs tabs.
- [x] Add failing tests that `app.js` only calls existing endpoints and never uses `innerHTML`.
- [x] Implement fetch calls, error display, health status and new-chat reset.
- [x] All frontend tests pass.

3. README and verification
- [x] Run the complete test suite (`uv run pytest -q`) — all pass.
- [x] Update `README.md` (tick frontend bonus, document the page and how to open it).
- [x] Verify the page manually against the real server and real model.
- [x] Commit, push, and create PR.
