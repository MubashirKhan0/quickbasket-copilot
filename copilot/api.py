from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, Field

from copilot.agent import build_agent
from copilot.config import get_model as get_configured_model, store_today
from copilot.logs import read_log_events
from copilot.safety import check_input
from copilot.store import Store
from copilot.triage import triage_message

DEFAULT_LOG_PATH = "logs/copilot.jsonl"
DEFAULT_PORT = 8000
STATIC_DIR = Path(__file__).resolve().parent / "static"


def get_model_dependency(request: Request) -> Any:
    """Return the configured chat model, built once per app and cached on app.state."""
    model = getattr(request.app.state, "model", None)
    if model is None:
        try:
            model = get_configured_model()
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=500, detail=f"Configuration error: {exc}"
            ) from exc
        request.app.state.model = model
    return model


def get_store_dependency(request: Request) -> Store:
    """Return the store, built once per app and cached on app.state."""
    store = getattr(request.app.state, "store", None)
    if store is None:
        try:
            store = Store(today=store_today())
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=500, detail=f"Configuration error: {exc}"
            ) from exc
        request.app.state.store = store
    return store


def get_checkpointer(request: Request) -> Any:
    """Return the in-memory checkpointer, built once per app and cached on app.state."""
    checkpointer = getattr(request.app.state, "checkpointer", None)
    if checkpointer is None:
        from langgraph.checkpoint.memory import InMemorySaver

        checkpointer = InMemorySaver()
        request.app.state.checkpointer = checkpointer
    return checkpointer


class ChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    tools_used: list[str] = Field(default_factory=list)


class TriageRequest(BaseModel):
    message: str


class TriageResponse(BaseModel):
    category: str
    priority: str
    language: str
    order_id: Optional[str] = None
    summary: str
    needs_human: bool


class LogsResponse(BaseModel):
    events: list[dict]


def _guard_message(message: str) -> None:
    """Reject blocked messages (G1, G2) with a 400 and the guardrail rule name."""
    reason = check_input(message)
    if reason is not None:
        raise HTTPException(status_code=400, detail=reason)


def _content_text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "\n".join(parts)
    return "" if content is None else str(content)


def _tool_call_name(call: Any) -> str | None:
    if isinstance(call, dict):
        name = call.get("name")
    else:
        name = getattr(call, "name", None)
    return str(name) if name else None


def _interrupt_value_from_chunk(chunk: Any) -> Any:
    if not isinstance(chunk, dict):
        return None
    interrupts = chunk.get("__interrupt__")
    if interrupts is None:
        for update in chunk.values():
            if isinstance(update, dict) and update.get("__interrupt__") is not None:
                interrupts = update["__interrupt__"]
                break
    if interrupts is None:
        return None
    first = interrupts[0] if isinstance(interrupts, (list, tuple)) else interrupts
    return getattr(first, "value", first)


def _stream_chat_turn(agent: Any, message: str, thread_id: str) -> tuple[str, list[str]]:
    """Run one chat turn, auto-rejecting any approval pause, and return reply/tools."""
    final_reply = ""
    requested_tools: list[str] = []
    payload: Any = {"messages": [{"role": "user", "content": message}]}
    config = {"configurable": {"thread_id": thread_id}}

    while True:
        interrupt_value = None
        for chunk in agent.stream(payload, config=config, stream_mode="updates"):
            if not isinstance(chunk, dict):
                continue
            chunk_interrupt = _interrupt_value_from_chunk(chunk)
            if chunk_interrupt is not None:
                interrupt_value = chunk_interrupt
            for node, update in chunk.items():
                if node == "__interrupt__" or not isinstance(update, dict):
                    continue
                for item in update.get("messages") or []:
                    if getattr(item, "type", None) != "ai":
                        continue
                    text = _content_text(item)
                    if text:
                        final_reply = text
                    for call in getattr(item, "tool_calls", None) or []:
                        name = _tool_call_name(call)
                        if name:
                            requested_tools.append(name)
        if interrupt_value is None:
            break

        action_requests = (
            interrupt_value.get("action_requests")
            if isinstance(interrupt_value, dict)
            else None
        ) or []
        for request in action_requests:
            if isinstance(request, dict):
                name = request.get("name")
                if name and str(name) not in requested_tools:
                    requested_tools.append(str(name))
        decisions = [
            {"type": "reject", "message": "Auto-rejected by API."}
            for _ in action_requests
        ] or [{"type": "reject", "message": "Auto-rejected by API."}]
        payload = Command(resume={"decisions": decisions})

    return final_reply, requested_tools


def _thread_exists(checkpointer: Any, thread_id: str) -> bool:
    """Return True when the checkpointer already holds state for this thread."""
    config = {"configurable": {"thread_id": thread_id}}
    try:
        return checkpointer.get_tuple(config) is not None
    except Exception:
        return True


def create_app() -> FastAPI:
    app = FastAPI(
        title="QuickBasket Support Copilot API",
        version="0.1.0",
    )

    @app.get("/health")
    def health_endpoint() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/chat", response_model=ChatResponse)
    def chat_endpoint(
        body: ChatRequest,
        model: Any = Depends(get_model_dependency),
        store: Store = Depends(get_store_dependency),
        checkpointer: Any = Depends(get_checkpointer),
    ) -> ChatResponse:
        _guard_message(body.message)

        thread_id = body.thread_id or f"api-{uuid.uuid4().hex[:12]}"
        if body.thread_id is not None and not _thread_exists(checkpointer, thread_id):
            raise HTTPException(status_code=404, detail="thread not found")

        agent = build_agent(model, store, checkpointer=checkpointer)
        reply, tools_used = _stream_chat_turn(agent, body.message, thread_id)
        return ChatResponse(thread_id=thread_id, reply=reply, tools_used=tools_used)

    @app.post("/triage", response_model=TriageResponse)
    def triage_endpoint(
        body: TriageRequest,
        model: Any = Depends(get_model_dependency),
    ) -> TriageResponse:
        _guard_message(body.message)

        triage = triage_message(body.message, model)
        return TriageResponse(
            category=triage.category,
            priority=triage.priority,
            language=triage.language,
            order_id=triage.order_id,
            summary=triage.summary,
            needs_human=triage.needs_human,
        )

    @app.get("/logs", response_model=LogsResponse)
    def logs_endpoint(
        last: Optional[int] = Query(None, ge=1, le=1000),
    ) -> LogsResponse:
        events = read_log_events(DEFAULT_LOG_PATH)
        if last is not None:
            events = events[-last:]
        return LogsResponse(events=events)

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
    return app


app = create_app()


def main() -> None:
    """Start the API server with uvicorn on PORT (default 8000)."""
    import uvicorn

    port = int(os.getenv("PORT", str(DEFAULT_PORT)))
    uvicorn.run("copilot.api:app", host="127.0.0.1", port=port, reload=False)


if __name__ == "__main__":
    main()
