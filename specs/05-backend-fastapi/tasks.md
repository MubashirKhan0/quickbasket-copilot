Tasks: Backend (FastAPI)
- Spec: specs/05-backend-fastapi/spec.md
- Plan: specs/05-backend-fastapi/plan.md
1. Add dependencies and create FastAPI app skeleton
- [x] Add `fastapi` and `uvicorn[standard]` to `pyproject.toml` dependencies.
- [x] Add `copilot/api.py` with `create_app()` and minimal `/health` endpoint.
- [x] Verify `uv run python -m copilot.api` starts server and `/health` returns ok.

2. Implement `/chat` endpoint with existing agent seam
- [x] Add failing tests for `/chat`: new thread, existing thread, guardrail rejections (empty, too long, jailbreak).
- [x] Implement `chat_endpoint` using `build_agent`, `InMemorySaver`, and the same streaming logic as CLI.
- [x] Wire model/store via FastAPI dependencies (`get_model_dependency`, `get_store_dependency`).
- [x] All chat tests pass with `FakeChatModel`.

3. Implement `/triage` endpoint with existing triage seam
- [x] Add failing tests for `/triage`: structured result, priority rules (safety/legal words).
- [x] Implement `triage_endpoint` calling `triage_message(message, model)`.
- [x] All triage tests pass with `FakeChatModel` structured outputs.

4. Implement `/logs` endpoint
- [x] Add failing test for `/logs?last=N` returning recent events.
- [x] Implement `logs_endpoint` using `read_log_events`.
- [x] Test passes.

5. Integration, README, and verification
- [x] Run complete test suite (`uv run pytest -q`) — all pass.
- [x] Update `README.md` with API endpoints and how to run the server.
- [x] Verify server starts with real model via `.env` and endpoints work manually.
- [ ] Commit, push, and create PR.
