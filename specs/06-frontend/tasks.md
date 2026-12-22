Tasks: Frontend
- Spec: specs/06-frontend/spec.md
- Plan: specs/06-frontend/plan.md
1. Serve static files from the existing API
- [ ] Add failing tests: `GET /` returns the staff page, assets return 200, unknown path returns 404.
- [ ] Mount `copilot/static` at `/` after API routes in `copilot/api.py` with a module-relative path.
- [ ] Tests pass and `/health` still works.

2. Build the staff page (chat, triage, logs)
- [ ] Add failing tests for required element IDs, no external resources and no secrets in static files.
- [ ] Add `index.html`, `styles.css` and `app.js` with chat, triage and logs tabs.
- [ ] Add failing tests that `app.js` only calls existing endpoints and never uses `innerHTML`.
- [ ] Implement fetch calls, error display, health status and new-chat reset.
- [ ] All frontend tests pass.

3. README and verification
- [ ] Run the complete test suite (`uv run pytest -q`) — all pass.
- [ ] Update `README.md` (tick frontend bonus, document the page and how to open it).
- [ ] Verify the page manually against the real server and real model.
- [ ] Commit, push, and create PR.
