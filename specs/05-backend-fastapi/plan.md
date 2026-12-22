# Plan: Backend (FastAPI)

- Spec: specs/05-backend-fastapi/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Add `fastapi` and `uvicorn` to `pyproject.toml`. Create a new `copilot/api.py` module that wires FastAPI endpoints to the existing copilot seams: `get_model()`, `Store()`, `build_agent()`, `triage_message()`, and `read_log_events()`. Reuse the exact same agent, tools, guardrails, and triage logic — no new business logic in the API layer. Add a `__main__` entry point so `uv run python -m copilot.api` starts the server. Write tests using `TestClient` and the fake model.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `pyproject.toml` | changed | Add `fastapi>=0.115` and `uvicorn[standard]>=0.32` to dependencies |
| `copilot/api.py` | new | FastAPI app with `/chat`, `/triage`, `/logs`, `/health` endpoints |
| `copilot/__init__.py` | new (or changed) | Export `app` if needed for testing |
| `tests/test_api.py` | new | Offline tests for all endpoints using `TestClient` and `FakeChatModel` |
| `README.md` | changed | Document API endpoints and how to run the server |

## 3. Data
No new persistent data. Thread state lives in `InMemorySaver` (same as CLI). Logs read from the same JSONL file.

`/chat` request:
```json
{ "thread_id": "optional-existing-id", "message": "customer message" }
```

`/chat` response:
```json
{ "thread_id": "generated-or-provided", "reply": "staff reply text", "tools_used": ["get_order", "check_refund"] }
```

`/triage` request:
```json
{ "message": "customer message" }
```

`/triage` response: `TicketTriage` model fields as JSON.

`/logs` response: array of log event objects (same as `read_log_events`).

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `create_app() -> FastAPI` | none | FastAPI app instance | Builds app once; wires endpoints |
| `chat_endpoint(body, model, store) -> dict` | request body, model, store | reply + thread_id + tools_used | Reuses `build_agent`, streams one turn, auto-rejects refund pauses |
| `triage_endpoint(body, model) -> dict` | request body, model | `TicketTriage` JSON | Calls `triage_message(message, model)` |
| `logs_endpoint(last) -> list[dict]` | optional int | recent log events | Calls `read_log_events` |
| `health_endpoint() -> dict` | none | `{ "status": "ok" }` | Liveness probe |
| `get_model_dependency() -> Any` | FastAPI dependency | chat model | Calls `copilot.config.get_model()`, raises 500 on config error |
| `get_store_dependency() -> Store` | FastAPI dependency | Store instance | Creates `Store()` per request (stateless, uses `store_today()`) |

## 5. Screens
CLI command to start server:
```bash
uv run python -m copilot.api
# or
uv run uvicorn copilot.api:app --host 0.0.0.0 --port 8000
```

Example requests:
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Where is my order QB-1001?"}'

curl -X POST http://localhost:8000/triage \
  -H "Content-Type: application/json" \
  -d '{"message": "Blender order QB-1008 not working"}'

curl "http://localhost:8000/logs?last=10"
curl http://localhost:8000/health
```

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_health_endpoint_returns_ok` | `/health` returns 200 + `{"status":"ok"}` | tests/test_api.py |
| `test_chat_creates_new_thread_and_replies` | POST `/chat` without thread_id returns reply + new thread_id | tests/test_api.py |
| `test_chat_continues_existing_thread` | POST `/chat` with valid thread_id continues conversation | tests/test_api.py |
| `test_chat_rejects_empty_message` | Empty message returns 400 (G1) | tests/test_api.py |
| `test_chat_rejects_too_long_message` | >500 char message returns 400 (G2) | tests/test_api.py |
| `test_chat_rejects_jailbreak_message` | Jailbreak phrase returns 400 (G2) | tests/test_api.py |
| `test_triage_endpoint_returns_structured_result` | POST `/triage` returns TicketTriage fields | tests/test_api.py |
| `test_triage_applies_priority_rules` | Safety/legal words affect priority and needs_human | tests/test_api.py |
| `test_logs_endpoint_returns_recent_events` | GET `/logs?last=5` returns last 5 log events | tests/test_api.py |
| `test_api_uses_fake_model_in_tests` | All tests pass with FakeChatModel, no real API | tests/test_api.py |

## 7. Risks
- FastAPI/Uvicorn version compatibility with Python 3.13 — pin reasonable versions in `pyproject.toml`.
- `InMemorySaver` is not shared across processes; if Uvicorn runs with multiple workers, thread state won't share. For this bonus, run with single worker (default).
- Model initialization at startup vs per-request — use FastAPI dependency injection so model/store are created per-request with the same seams as CLI.
- Guardrail errors must map to HTTP 400 with clear messages, not 500.
- Ensure `pyproject.toml` change is the only dependency modification.
