from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from langgraph.types import Command
from pydantic import BaseModel, Field

from copilot.agent import (
    LEAK_MARKER,
    build_agent,
    POLITE_MODEL_LIMIT_REPLY,
    POLITE_REFUND_LIMIT_REPLY,
)
from copilot.config import get_model as get_configured_model, store_today
from copilot.logs import read_log_events
from copilot.safety import check_input
from copilot.store import Store

MODEL: Any | None = None
STORE: Store | None = None
CHECKPOINTER: Any = None


def get_model_dependency() -> Any:
    global MODEL
    if MODEL is None:
        try:
            MODEL = get_configured_model()
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Configuration error: {exc}") from exc
    return MODEL


def get_store_dependency() -> Store:
    global STORE
    if STORE is None:
        try:
            STORE = Store(today=store_today())
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Configuration error: {exc}") from exc
    return STORE


def get_checkpointer() -> Any:
    global CHECKPOINTER
    if CHECKPOINTER is None:
        from langgraph.checkpoint.memory import InMemorySaver
        CHECKPOINTER = InMemorySaver()
    return CHECKPOINTER


def _validate_message(message: str) -> None:
    """Validate message against guardrails G1 and G2 (empty, too long, jailbreak)."""
    if not message or not message.strip():
        raise HTTPException(status_code=400, detail="empty")
    if len(message) > 500:
        raise HTTPException(status_code=400, detail="too_long")
    check_result = check_input(message)
    if check_result == "jailbreak":
        raise HTTPException(status_code=400, detail="jailbreak")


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


class ChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None

    def validate_message(self) -> None:
        if not self.message or not self.message.strip():
            raise HTTPException(status_code=400, detail="empty")
        if len(self.message) > 500:
            raise HTTPException(status_code=400, detail="too_long")
        check_result = check_input(self.message)
        if check_result == "jailbreak":
            raise HTTPException(status_code=400, detail="jailbreak")


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    tools_used: list[str] = []


class TriageRequest(BaseModel):
    message: str

    def validate_message(self) -> None:
        if not self.message or not self.message.strip():
            raise HTTPException(status_code=400, detail="empty")
        if len(self.message) > 500:
            raise HTTPException(status_code=400, detail="too_long")
        check_result = check_input(self.message)
        if check_result == "jailbreak":
            raise HTTPException(status_code=400, detail="jailbreak")


class TriageResponse(BaseModel):
    category: str
    priority: str
    language: str
    order_id: Optional[str] = None
    summary: str
    needs_human: bool


class LogsResponse(BaseModel):
    events: list[dict]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: model and store are initialized lazily via dependencies
    yield
    # Shutdown: nothing to clean up for InMemorySaver


def create_app() -> FastAPI:
    app = FastAPI(
        title="QuickBasket Support Copilot API",
        version="0.1.0",
        lifespan=lifespan,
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
        body.validate_message()

        thread_id = body.thread_id or f"api-{uuid.uuid4().hex[:12]}"

        # Build agent with the provided store and checkpointer
        agent = build_agent(model, store, checkpointer=checkpointer)

        # If using existing thread_id, verify it exists in checkpointer
        if body.thread_id is not None:
            try:
                state = checkpointer.get({"configurable": {"thread_id": thread_id}})
                if state is None:
                    raise HTTPException(status_code=404, detail="thread not found")
            except HTTPException:
                raise
            except Exception:
                # If checkpointer doesn't support get or other error, try a different approach
                # Check if there's any state by trying to get the tuple
                try:
                    tuple_result = checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
                    if tuple_result is None:
                        raise HTTPException(status_code=404, detail="thread not found")
                except HTTPException:
                    raise
                except Exception:
                    # If we can't verify, proceed anyway
                    pass

        reply, tools_used = _stream_chat_turn(agent, body.message, thread_id)

        # Handle polite limit replies
        if reply == POLITE_MODEL_LIMIT_REPLY or reply == POLITE_REFUND_LIMIT_REPLY:
            pass  # Return as-is

        return ChatResponse(thread_id=thread_id, reply=reply, tools_used=tools_used)

    @app.post("/triage", response_model=TriageResponse)
    def triage_endpoint(
        body: TriageRequest,
        model: Any = Depends(get_model_dependency),
    ) -> TriageResponse:
        body.validate_message()

        from copilot.triage import triage_message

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
    def logs_endpoint(last: Optional[int] = Query(None, ge=1, le=1000)) -> LogsResponse:
        # TODO: implement using read_log_events
        raise HTTPException(status_code=501, detail="Not implemented yet")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("copilot.api:app", host="0.0.0.0", port=8000, reload=False)