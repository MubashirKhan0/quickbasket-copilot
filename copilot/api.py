from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from copilot.config import get_model as get_configured_model, store_today
from copilot.logs import read_log_events
from copilot.store import Store

MODEL: Any | None = None
STORE: Store | None = None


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


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=500)
    thread_id: Optional[str] = None


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    tools_used: list[str] = []


class TriageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=500)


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
    ) -> ChatResponse:
        # TODO: implement using build_agent and streaming logic
        raise HTTPException(status_code=501, detail="Not implemented yet")

    @app.post("/triage", response_model=TriageResponse)
    def triage_endpoint(
        body: TriageRequest,
        model: Any = Depends(get_model_dependency),
    ) -> TriageResponse:
        # TODO: implement using triage_message
        raise HTTPException(status_code=501, detail="Not implemented yet")

    @app.get("/logs", response_model=LogsResponse)
    def logs_endpoint(last: Optional[int] = Query(None, ge=1, le=1000)) -> LogsResponse:
        # TODO: implement using read_log_events
        raise HTTPException(status_code=501, detail="Not implemented yet")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("copilot.api:app", host="0.0.0.0", port=8000, reload=False)