# Spec: Backend (FastAPI)

- Feature: 05 Backend (FastAPI) (bonus)
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Provide a FastAPI web server that exposes the QuickBasket Support Copilot functionality as a REST API, so that a frontend or other clients can interact with the copilot over HTTP instead of only through the CLI.

## 2. User stories
- As a developer, I want a REST API to send customer messages and receive prepared staff replies, so that I can build a web or mobile frontend for support staff.
- As a developer, I want the triage endpoint available via HTTP, so that incoming messages can be classified before routing.
- As a developer, I want log access via HTTP, so that audit tools can read JSONL logs without file system access.
- As a developer, I want the API to reuse the exact same copilot logic (agent, tools, guardrails, triage) as the CLI, so that behavior is identical and there is no code duplication.

## 3. Rules
- The API must use the existing model seam (`copilot.config.get_model`), store seam (`copilot.store.Store`), and triage seam (`copilot.triage.triage_message`) — no new model or store creation inside the API layer.
- All endpoints must enforce the same guardrails (G1–G12) and privacy rules (R5, R18) as the CLI.
- Chat endpoint must maintain conversation state per thread/session using the existing LangGraph checkpointer (InMemorySaver).
- The API must not add new packages beyond FastAPI and Uvicorn (standard ASGI server).
- Authentication/authorization is out of scope for this bonus; the API runs on localhost for staff tooling.

## 4. Acceptance criteria
- POST `/chat` with `{ "thread_id": "abc", "message": "Where is my order QB-1001?" }` returns `{ "reply": "...", "tools_used": ["get_order"], "thread_id": "abc" }` — same reply the CLI agent would produce.
- POST `/chat` without `thread_id` creates a new thread and returns its ID.
- POST `/triage` with `{ "message": "Blender order QB-1008 not working" }` returns the structured triage result (same as CLI `triage` command).
- GET `/logs` returns recent log events (same as CLI `logs` command) with optional `?last=20` query parameter.
- GET `/health` returns `{ "status": "ok" }` for liveness checks.
- All endpoints work with the configured model via `.env` and return clear 500 errors if configuration is missing.
- Running `uv run python -m copilot.api` starts the server on `http://localhost:8000` (configurable via `PORT` env var).
- Existing CLI commands (`chat`, `triage`, `logs`) continue to work unchanged.
- Tests use the fake model and test client; no real API keys needed.

## 5. Edge cases
- Invalid `thread_id` on `/chat` returns 404.
- Empty or too-long message on `/chat` or `/triage` returns 400 with guardrail error.
- Model configuration missing returns 500 with clear message.
- Concurrent requests on different threads do not share state.
- Log endpoint respects `last` parameter and returns valid JSONL lines.

## 6. Not included
- Authentication, API keys, or multi-user sessions.
- Database persistence for threads, logs, or tickets (InMemorySaver only).
- WebSocket or streaming responses (simple request/response only).
- Frontend/UI (separate bonus).
- Rate limiting, CORS, or production hardening.
- New packages beyond `fastapi` and `uvicorn`.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Should the API support streaming responses? | No, simple request/response is fine for this bonus. |
| Should threads persist across server restarts? | No, InMemorySaver is sufficient. |
| Do we need to add `fastapi` and `uvicorn` to `pyproject.toml`? | Yes, this is the only dependency change allowed for this bonus. |

## 8. Change log
- v1 (2026-12-22): first version for the FastAPI backend bonus.

## 9. Verification checklist before status changes
- [ ] Spec covers all endpoints and reuses existing seams.
- [ ] No new business logic in API layer — only HTTP wiring.
- [ ] Acceptance criteria match CLI behavior.
- [ ] Only `fastapi` and `uvicorn` added to dependencies.
- [ ] Tests can run offline with fake model.
