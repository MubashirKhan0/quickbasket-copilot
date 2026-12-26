from __future__ import annotations

import os
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, Field, field_validator

from copilot.agent import build_agent
from copilot.config import (
    get_db_path,
    get_embeddings,
    get_model as get_configured_model,
    get_pinecone_settings,
    get_vector_client,
    store_today,
)
from copilot.customer_agent import (
    build_customer_agent,
    chat_once,
    check_login,
    load_customers,
)
from copilot.knowledge import HelpSearch
from copilot.logs import read_log_events, safe_log_event
from copilot.safety import BLOCKED_REPLY, check_input, mask_pii
from copilot.staff_auth import StaffAuth
from copilot.store import Store
from copilot.tickets import REASONS, TicketDesk, detect_handover
from copilot.triage import triage_message

DEFAULT_LOG_PATH = "logs/copilot.jsonl"
DEFAULT_PORT = 8000
STATIC_DIR = Path(__file__).resolve().parent / "static"
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

DEFAULT_MAX_MESSAGES = 20
MESSAGE_WINDOW_SECONDS = 10 * 60
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_SECONDS = 10 * 60
LOGIN_LOCK_SECONDS = 10 * 60
LOGIN_ERROR_DETAIL = "Wrong customer ID or digits."
LOGIN_LOCKED_DETAIL = "Too many wrong login attempts. Please try again in 10 minutes."
RATE_LIMIT_DETAIL = "You have sent too many messages. Please wait a few minutes and try again."
CHAT_ERROR_REPLY = (
    "Sorry, something went wrong while helping you. Please try again, or I can create "
    "a support ticket for you."
)
TICKET_REPLY_PHRASE = "Our team replies within 24 hours."
AUTH_HEADER_PATTERN = re.compile(r"^Bearer ([A-Za-z0-9_-]+)$")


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
            store = Store(today=store_today(), db_path=get_db_path())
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


class LoginRequest(BaseModel):
    customer_id: str
    last4: str


class StaffLoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class CustomerChatRequest(BaseModel):
    chat_id: str = Field(min_length=1)
    message: str

    @field_validator("chat_id")
    @classmethod
    def _strip_chat_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("chat_id is required.")
        return stripped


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


def _normalize_ticket(ticket: Any) -> dict[str, str] | None:
    if not isinstance(ticket, dict):
        return None
    ticket_id = ticket.get("ticket_id")
    if ticket_id is None or not str(ticket_id).strip():
        return None
    return {
        "ticket_id": str(ticket_id),
        "status": str(ticket.get("status") or "open"),
    }


def _append_ticket_footer(reply: str, ticket: dict[str, str] | None) -> str:
    if ticket is None:
        return reply
    ticket_id = str(ticket.get("ticket_id") or "")
    if not ticket_id:
        return reply
    status = str(ticket.get("status") or "open")
    base = (reply or "").rstrip()
    # G3: a blocked message must stay the exact guarded reply.
    if base.strip() == BLOCKED_REPLY:
        return base
    if base.endswith(TICKET_REPLY_PHRASE) and ticket_id in base and status in base:
        return base
    footer = f"Ticket {ticket_id} ({status}). {TICKET_REPLY_PHRASE}"
    if not base:
        return footer
    return f"{base}\n\n{footer}"


def create_app(
    model: Any = None,
    store: Store | None = None,
    desk: Any = None,
    search: Any = None,
    customers: dict[str, dict[str, Any]] | None = None,
    log_path: str | Path = DEFAULT_LOG_PATH,
    frontend_origin: str | None = None,
    max_messages: int | None = None,
) -> FastAPI:
    app = FastAPI(
        title="QuickBasket Support Copilot API",
        version="0.1.0",
    )

    raw_origin = (
        frontend_origin
        if frontend_origin is not None
        else os.getenv("FRONTEND_ORIGIN", "")
    )
    allowed_origins = [
        part.strip().rstrip("/")
        for part in raw_origin.split(",")
        if part.strip()
    ]
    if allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.state.model = model
    app.state.store = store
    app.state.staff_auth = StaffAuth(get_db_path())
    resolved_model = model
    resolved_store = store
    resolved_desk = desk
    resolved_search = search
    resolved_customers = customers
    customer_agent_instance: Any = None
    log_file = Path(log_path)

    sessions: dict[str, str] = {}
    login_failures: dict[str, list[float]] = {}
    login_locks: dict[str, float] = {}
    chat_times: dict[str, list[float]] = {}

    def _customers_map() -> dict[str, dict[str, Any]]:
        nonlocal resolved_customers
        if resolved_customers is None:
            resolved_customers = load_customers()
        return resolved_customers

    def _get_app_model() -> Any:
        nonlocal resolved_model
        if resolved_model is None:
            existing = getattr(app.state, "model", None)
            resolved_model = existing if existing is not None else get_configured_model()
            app.state.model = resolved_model
        return resolved_model

    def _get_app_store() -> Store:
        nonlocal resolved_store
        if resolved_store is None:
            existing = getattr(app.state, "store", None)
            resolved_store = (
                existing
                if existing is not None
                else Store(today=store_today(), db_path=get_db_path())
            )
            app.state.store = resolved_store
        return resolved_store

    def _get_desk() -> Any:
        nonlocal resolved_desk
        if resolved_desk is None:
            resolved_desk = TicketDesk(db_path=get_db_path())
        return resolved_desk

    def _sync_desk_model(desk_obj: Any) -> None:
        """Give the desk the app model for triage when it has none yet."""
        if getattr(desk_obj, "model", None) is not None:
            return
        candidate = resolved_model if resolved_model is not None else getattr(app.state, "model", None)
        if candidate is None:
            try:
                candidate = _get_app_model()
            except Exception:
                candidate = None
        if candidate is not None:
            try:
                desk_obj.model = candidate
            except Exception:
                pass

    def _get_search() -> Any:
        nonlocal resolved_search
        if resolved_search is None:
            settings = get_pinecone_settings()
            raw_min_score = os.getenv("MIN_SCORE", "0.6").strip() or "0.6"
            try:
                min_score = float(raw_min_score)
            except ValueError:
                min_score = 0.6
            resolved_search = HelpSearch(
                get_vector_client(),
                get_embeddings(),
                collection=settings["namespace"],
                min_score=min_score,
            )
        return resolved_search

    def _get_customer_agent() -> Any:
        nonlocal customer_agent_instance
        if customer_agent_instance is None:
            customer_agent_instance = build_customer_agent(
                model=_get_app_model(),
                store=_get_app_store(),
                desk=_get_desk(),
                search=_get_search(),
                customers=_customers_map(),
                log_path=log_file,
            )
        return customer_agent_instance

    def _max_messages_limit() -> int:
        if max_messages is not None:
            return max(0, int(max_messages))
        raw = os.getenv("MAX_MESSAGES_PER_10_MIN", "").strip() or str(DEFAULT_MAX_MESSAGES)
        try:
            value = int(raw)
        except ValueError:
            return DEFAULT_MAX_MESSAGES
        return value if value > 0 else DEFAULT_MAX_MESSAGES

    def _require_session(authorization: str | None) -> tuple[str, str]:
        if not isinstance(authorization, str):
            raise HTTPException(status_code=401, detail="Not authenticated.")
        match = AUTH_HEADER_PATTERN.fullmatch(authorization)
        if match is None:
            raise HTTPException(status_code=401, detail="Not authenticated.")
        token = match.group(1)
        customer_id = sessions.get(token)
        if customer_id is None:
            raise HTTPException(status_code=401, detail="Not authenticated.")
        return token, customer_id

    @app.get("/health")
    def health_endpoint() -> dict[str, str]:
        return {"status": "ok"}

    def _require_staff(authorization: str | None = Header(default=None, alias="Authorization")) -> dict:
        if not isinstance(authorization, str):
            raise HTTPException(status_code=401, detail="Staff authentication required.")
        match = AUTH_HEADER_PATTERN.fullmatch(authorization)
        if match is None:
            raise HTTPException(status_code=401, detail="Staff authentication required.")
        principal = app.state.staff_auth.authenticate(match.group(1))
        if principal is None:
            raise HTTPException(status_code=401, detail="Staff session is invalid or expired.")
        return principal

    @app.post("/staff/login")
    def staff_login(body: StaffLoginRequest) -> dict:
        result = app.state.staff_auth.login(body.username, body.password)
        if result is None:
            raise HTTPException(status_code=401, detail="Invalid staff username or password.")
        return result

    @app.post("/staff/logout")
    def staff_logout(
        principal: dict = Depends(_require_staff),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict:
        if authorization is not None:
            match = AUTH_HEADER_PATTERN.fullmatch(authorization)
            if match is not None:
                app.state.staff_auth.logout(match.group(1))
        return {"ok": True}

    @app.get("/staff/me")
    def staff_me(principal: dict = Depends(_require_staff)) -> dict:
        return principal

    @app.post("/staff/chat", response_model=ChatResponse)
    def staff_chat_endpoint(
        body: ChatRequest,
        principal: dict = Depends(_require_staff),
        model: Any = Depends(get_model_dependency),
        store: Store = Depends(get_store_dependency),
        checkpointer: Any = Depends(get_checkpointer),
    ) -> ChatResponse:
        _guard_message(body.message)
        thread_id = body.thread_id or f"staff-{uuid.uuid4().hex[:12]}"
        if body.thread_id is not None and not _thread_exists(checkpointer, thread_id):
            raise HTTPException(status_code=404, detail="thread not found")
        agent = build_agent(model, store, checkpointer=checkpointer)
        reply, tools_used = _stream_chat_turn(agent, body.message, thread_id)
        return ChatResponse(thread_id=thread_id, reply=reply, tools_used=tools_used)

    @app.post("/staff/triage", response_model=TriageResponse)
    def staff_triage_endpoint(
        body: TriageRequest,
        principal: dict = Depends(_require_staff),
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

    @app.get("/staff/logs", response_model=LogsResponse)
    def staff_logs_endpoint(
        principal: dict = Depends(_require_staff),
        last: Optional[int] = Query(None, ge=1, le=1000),
    ) -> LogsResponse:
        events = read_log_events(str(log_file))
        if last is not None:
            events = events[-last:]
        return LogsResponse(events=events)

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

    @app.get("/api/health")
    def api_health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/login")
    def api_login(body: LoginRequest) -> dict[str, Any]:
        customer_id_input = body.customer_id.strip()
        attempt_key = customer_id_input.upper()
        now = time.monotonic()

        locked_until = login_locks.get(attempt_key)
        if locked_until is not None:
            if now < locked_until:
                safe_log_event(
                    log_file,
                    "rate_limited",
                    level="WARNING",
                    customer_id=attempt_key or "unknown",
                )
                raise HTTPException(status_code=429, detail=LOGIN_LOCKED_DETAIL)
            login_locks.pop(attempt_key, None)
            login_failures.pop(attempt_key, None)

        customers_map = _customers_map()
        if check_login(customers_map, customer_id_input, body.last4):
            customer = customers_map.get(customer_id_input) or customers_map.get(attempt_key)
            if customer is None:
                customer = next(
                    (
                        entry
                        for key, entry in customers_map.items()
                        if str(key).upper() == attempt_key
                    ),
                    None,
                )
            canonical_id = str((customer or {}).get("customer_id") or customer_id_input)
            login_failures.pop(attempt_key, None)
            login_locks.pop(attempt_key, None)
            token = secrets.token_urlsafe(32)
            sessions[token] = canonical_id
            safe_log_event(log_file, "login", customer_id=canonical_id, ok=True)
            return {
                "token": token,
                "customer_id": canonical_id,
                "name": str((customer or {}).get("name", "")),
            }

        recent = [
            stamp
            for stamp in login_failures.get(attempt_key, [])
            if now - stamp <= LOGIN_FAILURE_WINDOW_SECONDS
        ]
        recent.append(now)
        login_failures[attempt_key] = recent
        if len(recent) >= LOGIN_FAILURE_LIMIT:
            login_locks[attempt_key] = now + LOGIN_LOCK_SECONDS
        safe_log_event(
            log_file,
            "login",
            level="WARNING",
            customer_id=customer_id_input or "unknown",
            ok=False,
        )
        raise HTTPException(status_code=401, detail=LOGIN_ERROR_DETAIL)

    @app.post("/api/logout")
    def api_logout(
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, bool]:
        token, _customer_id = _require_session(authorization)
        sessions.pop(token, None)
        return {"ok": True}

    @app.get("/api/tickets")
    def api_tickets(
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        _token, customer_id = _require_session(authorization)
        try:
            tickets = _get_desk().for_customer(customer_id)
        except Exception as exc:
            safe_log_event(
                log_file,
                "error",
                customer_id=customer_id,
                where="api_tickets",
                error=f"{type(exc).__name__}: could not list tickets",
            )
            raise HTTPException(
                status_code=503, detail="Tickets are unavailable right now."
            ) from None
        return {"tickets": tickets}

    @app.post("/api/chat")
    def api_chat(
        body: CustomerChatRequest,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        _token, customer_id = _require_session(authorization)
        now = time.monotonic()
        limit = _max_messages_limit()
        recent_messages = [
            stamp
            for stamp in chat_times.get(customer_id, [])
            if now - stamp < MESSAGE_WINDOW_SECONDS
        ]
        if len(recent_messages) >= limit:
            chat_times[customer_id] = recent_messages
            safe_log_event(
                log_file,
                "rate_limited",
                level="WARNING",
                customer_id=customer_id,
            )
            raise HTTPException(status_code=429, detail=RATE_LIMIT_DETAIL)
        recent_messages.append(now)
        chat_times[customer_id] = recent_messages

        thread_id = f"{customer_id}:{body.chat_id}"
        handover_ticket: dict[str, str] | None = None
        handover_reason = detect_handover(body.message)
        if handover_reason is not None:
            try:
                desk_obj = _get_desk()
                _sync_desk_model(desk_obj)
                clean_message = mask_pii(" ".join(body.message.strip().split()))
                summary = (
                    clean_message[:200]
                    or f"Customer requested handover ({handover_reason})."
                )
                chat_summary = mask_pii(body.message.strip())[:500]
                result = desk_obj.create(
                    customer_id=customer_id,
                    reason=handover_reason,
                    summary=summary,
                    priority=REASONS.get(handover_reason, "normal"),
                    chat_summary=chat_summary,
                )
            except Exception as exc:
                safe_log_event(
                    log_file,
                    "error",
                    customer_id=customer_id,
                    thread_id=thread_id,
                    where="handover_ticket",
                    error=f"{type(exc).__name__}: could not create handover ticket",
                )
                return {
                    "chat_id": body.chat_id,
                    "reply": CHAT_ERROR_REPLY,
                    "sources": [],
                    "ticket": None,
                }
            if (
                not isinstance(result, dict)
                or result.get("ok") is not True
                or not result.get("ticket_id")
            ):
                safe_log_event(
                    log_file,
                    "error",
                    customer_id=customer_id,
                    thread_id=thread_id,
                    where="handover_ticket",
                    error="Ticket desk could not create the handover ticket",
                )
                return {
                    "chat_id": body.chat_id,
                    "reply": CHAT_ERROR_REPLY,
                    "sources": [],
                    "ticket": None,
                }
            handover_ticket = {
                "ticket_id": str(result["ticket_id"]),
                "status": str(result.get("status") or "open"),
            }
            triage_priority = REASONS.get(handover_reason, "normal")
            try:
                stored = (
                    desk_obj.get(handover_ticket["ticket_id"])
                    if hasattr(desk_obj, "get")
                    else None
                )
                if isinstance(stored, dict) and stored.get("priority"):
                    triage_priority = str(stored["priority"])
            except Exception:
                pass
            if result.get("existing") is not True:
                safe_log_event(
                    log_file,
                    "ticket_created",
                    thread_id=thread_id,
                    customer_id=customer_id,
                    ticket_id=handover_ticket["ticket_id"],
                    reason=handover_reason,
                    priority=triage_priority,
                )
            safe_log_event(
                log_file,
                "escalated",
                thread_id=thread_id,
                customer_id=customer_id,
                reason=handover_reason,
                ticket_id=handover_ticket["ticket_id"],
            )

        try:
            agent = _get_customer_agent()
            result = chat_once(agent, customer_id, body.chat_id, body.message)
            reply = str(result.get("reply") or "")
            sources = [str(item) for item in (result.get("sources") or [])]
            agent_ticket = _normalize_ticket(result.get("ticket"))
        except Exception as exc:
            safe_log_event(
                log_file,
                "error",
                customer_id=customer_id,
                thread_id=thread_id,
                where="customer_chat",
                error=f"{type(exc).__name__}: customer chat failed",
            )
            reply = CHAT_ERROR_REPLY
            sources = []
            agent_ticket = None

        ticket = agent_ticket if agent_ticket is not None else handover_ticket
        reply = _append_ticket_footer(reply, ticket)
        return {
            "chat_id": body.chat_id,
            "reply": reply,
            "sources": sources,
            "ticket": ticket,
        }

    app.mount("/web", StaticFiles(directory=WEB_DIR, html=True), name="customer-web")
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
    return app


app = create_app(
    log_path="/tmp/copilot.jsonl"
    if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME")
    else DEFAULT_LOG_PATH
)


def main() -> None:
    """Start the API server with uvicorn on PORT (default 8000)."""
    import uvicorn

    port = int(os.getenv("PORT", str(DEFAULT_PORT)))
    uvicorn.run("copilot.api:app", host="127.0.0.1", port=port, reload=False)


if __name__ == "__main__":
    main()
