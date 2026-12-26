import json
from pathlib import Path

import pytest
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

import copilot.config as config_module
from copilot.config import get_model, store_today
from copilot.store import Store
from tests.fakes import FakeChatModel, fake_embeddings, memory_pinecone


# ---------------------------------------------------------------------------
# S6: Scripted fake chat model
# ---------------------------------------------------------------------------

def test_S6a_fake_model_returns_scripted_text_and_records_messages() -> None:
    model = FakeChatModel(["First reply", "Second reply"])

    first = model.invoke([HumanMessage(content="Hello")])
    second = model.invoke([HumanMessage(content="Again")])

    assert first.content == "First reply"
    assert second.content == "Second reply"
    assert len(model.received_messages) == 2
    assert model.received_messages[0][0].content == "Hello"
    assert model.received_messages[1][0].content == "Again"


@tool
def add_numbers(a: int, b: int) -> str:
    """Add two whole numbers and return the sum as text."""
    return str(a + b)


def test_S6b_fake_model_calls_tool_inside_agent() -> None:
    model = FakeChatModel(
        [
            {
                "tool_call": {
                    "name": "add_numbers",
                    "args": {"a": 2, "b": 3},
                    "id": "call_add_1",
                }
            },
            "The answer is 5.",
        ]
    )
    agent = create_agent(model=model, tools=[add_numbers])

    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Add 2 and 3"}]}
    )

    assert result["messages"][-1].content == "The answer is 5."
    assert len(model.received_messages) == 2
    second_call_messages = model.received_messages[1]
    tool_messages = [m for m in second_call_messages if m.type == "tool"]
    assert len(tool_messages) == 1
    assert tool_messages[0].content == "5"


class SampleOutput(BaseModel):
    label: str
    count: int


def test_S6c_fake_model_returns_scripted_structured_output() -> None:
    expected = SampleOutput(label="ok", count=2)
    model = FakeChatModel([], structured_outputs=[expected])

    structured = model.with_structured_output(SampleOutput)
    result = structured.invoke("Give me a sample")

    assert result == expected


# ---------------------------------------------------------------------------
# S7: Setup checks
# ---------------------------------------------------------------------------

def test_S7a_supplied_data_loads_25_orders_and_20_products() -> None:
    data_dir = Path(__file__).resolve().parent.parent / "data"
    orders = json.loads((data_dir / "orders.json").read_text(encoding="utf-8"))
    products = json.loads((data_dir / "products.json").read_text(encoding="utf-8"))

    assert len(orders) == 25
    assert len(products) == 20

    store = Store(data_dir=data_dir, today="2026-12-21")
    assert store.get_order("QB-1001") is not None
    assert store.find_products("banana")


def test_S7b_fake_model_runs_real_store_tool_in_agent() -> None:
    store = Store(today="2026-12-21")

    @tool
    def lookup_order(order_id: str) -> str:
        """Look up one QuickBasket order by its order ID."""
        order = store.get_order(order_id)
        if order is None:
            return json.dumps({"found": False, "message": "Order not found."})
        return json.dumps(order, ensure_ascii=False)

    model = FakeChatModel(
        [
            {"tool_call": {"name": "lookup_order", "args": {"order_id": "QB-1001"}}},
            "Order QB-1001 was delivered.",
        ]
    )
    agent = create_agent(model=model, tools=[lookup_order])

    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Where is QB-1001?"}]}
    )

    assert result["messages"][-1].content == "Order QB-1001 was delivered."
    tool_messages = [m for m in model.received_messages[1] if m.type == "tool"]
    assert len(tool_messages) == 1
    payload = json.loads(tool_messages[0].content)
    assert payload["order_id"] == "QB-1001"
    assert payload["status"] == "delivered"


def test_S7c_settings_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STORE_TODAY", "2026-12-21")
    assert store_today() == "2026-12-21"

    monkeypatch.delenv("STORE_TODAY", raising=False)
    with pytest.raises(RuntimeError, match="STORE_TODAY"):
        store_today()

    captured: dict[str, object] = {}

    class DummyModel:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    def fake_chat_groq(**kwargs: object) -> DummyModel:
        captured.clear()
        captured.update(kwargs)
        return DummyModel(**kwargs)

    monkeypatch.setenv("MODEL", "groq:openai/gpt-oss-20b")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "12")
    monkeypatch.setattr(config_module, "ChatGroq", fake_chat_groq)

    model = get_model()
    assert isinstance(model, DummyModel)
    assert captured["model"] == "openai/gpt-oss-20b"
    assert captured["api_key"] == "test-groq-key"
    assert "temperature" not in captured


# ---------------------------------------------------------------------------
# R29, R40: provider/model/key settings and safe configuration errors
# ---------------------------------------------------------------------------

def test_R29b_settings_supply_provider_model_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL", "groq:llama-3.3-70b-versatile")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-value")
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "6")
    groq_calls: list[dict[str, object]] = []

    def fake_groq(**kwargs: object) -> object:
        groq_calls.append(dict(kwargs))
        return "groq-model"

    monkeypatch.setattr(config_module, "ChatGroq", fake_groq)
    assert get_model() == "groq-model"
    assert groq_calls[0]["model"] == "llama-3.3-70b-versatile"
    assert groq_calls[0]["api_key"] == "gsk-test-value"

    monkeypatch.setenv("MODEL", "google_genai:gemini-3.1-flash-lite")
    monkeypatch.setenv("GOOGLE_API_KEY", "google-test-value")
    google_calls: list[dict[str, object]] = []

    def fake_init_chat_model(*args: object, **kwargs: object) -> object:
        google_calls.append({"args": args, **kwargs})
        return "google-model"

    monkeypatch.setattr(config_module, "init_chat_model", fake_init_chat_model)
    assert get_model() == "google-model"
    assert google_calls[0]["args"][0] == "gemini-3.1-flash-lite"
    assert google_calls[0]["model_provider"] == "google_genai"
    assert google_calls[0]["api_key"] == "google-test-value"


def test_R29c_missing_model_setting_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MODEL", raising=False)
    with pytest.raises(RuntimeError, match="MODEL"):
        get_model()

    monkeypatch.setenv("MODEL", "   ")
    with pytest.raises(RuntimeError, match="MODEL"):
        get_model()


def test_R40a_config_errors_name_setting_without_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "gsk-super-secret-value-123"

    monkeypatch.setenv("MODEL", "groq:openai/gpt-oss-20b")
    monkeypatch.setenv("GROQ_API_KEY", secret)
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "not-a-number")
    with pytest.raises(RuntimeError) as bad_rate:
        get_model()
    assert "REQUESTS_PER_MINUTE" in str(bad_rate.value)
    assert secret not in str(bad_rate.value)

    monkeypatch.setenv("REQUESTS_PER_MINUTE", "0")
    with pytest.raises(RuntimeError) as zero_rate:
        get_model()
    assert "REQUESTS_PER_MINUTE" in str(zero_rate.value)

    monkeypatch.setenv("REQUESTS_PER_MINUTE", "6")
    monkeypatch.setenv("MODEL", "unknown_provider:some-model")
    with pytest.raises(RuntimeError) as bad_provider:
        get_model()
    assert "MODEL" in str(bad_provider.value)
    assert secret not in str(bad_provider.value)

    monkeypatch.setenv("MODEL", "groq:")
    with pytest.raises(RuntimeError) as bad_model_name:
        get_model()
    assert "MODEL" in str(bad_model_name.value)
    assert secret not in str(bad_model_name.value)

    monkeypatch.setenv("MODEL", "just-a-model-without-provider")
    with pytest.raises(RuntimeError) as no_provider:
        get_model()
    assert "MODEL" in str(no_provider.value)
    assert secret not in str(no_provider.value)

    monkeypatch.setenv("MODEL", "groq:openai/gpt-oss-20b")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(RuntimeError) as missing_key:
        get_model()
    assert "GROQ_API_KEY" in str(missing_key.value)

    monkeypatch.setenv("MODEL", "google_genai:gemini-3.1-flash-lite")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(RuntimeError) as missing_google_key:
        get_model()
    assert "GOOGLE_API_KEY" in str(missing_google_key.value)


# ---------------------------------------------------------------------------
# P3, P4, P5: Phase 2 embeddings, Pinecone client and offline fakes
# ---------------------------------------------------------------------------

def test_P3a_get_embeddings_uses_settings_without_task_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, object] = {}

    class DummyEmbeddings:
        def __init__(self, **kwargs: object) -> None:
            calls.update(kwargs)

    monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google-key")
    monkeypatch.setattr(config_module, "GoogleGenerativeAIEmbeddings", DummyEmbeddings)

    embeddings = config_module.get_embeddings()

    assert isinstance(embeddings, DummyEmbeddings)
    assert calls["model"] == "gemini-embedding-001"
    assert calls["output_dimensionality"] == 768
    assert calls["google_api_key"] == "test-google-key"
    assert "task_type" not in calls

    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
        config_module.get_embeddings()

    monkeypatch.setenv("GOOGLE_API_KEY", "test-google-key")
    monkeypatch.setenv("EMBEDDING_DIM", "not-a-number")
    with pytest.raises(RuntimeError, match="EMBEDDING_DIM"):
        config_module.get_embeddings()


def test_P3b_get_vector_client_requires_pinecone_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("PINECONE_INDEX", "PINECONE_NAMESPACE", "PINECONE_CLOUD", "PINECONE_REGION"):
        monkeypatch.delenv(name, raising=False)

    assert config_module.get_pinecone_settings() == {
        "index": "quickbasket-help",
        "namespace": "quickbasket_help",
        "cloud": "aws",
        "region": "us-east-1",
    }

    calls: list[dict[str, object]] = []

    class DummyPinecone:
        def __init__(self, **kwargs: object) -> None:
            calls.append(dict(kwargs))

    monkeypatch.setattr(config_module, "Pinecone", DummyPinecone)
    monkeypatch.setenv("PINECONE_API_KEY", "pc-test-secret")

    client = config_module.get_vector_client()

    assert isinstance(client, DummyPinecone)
    assert calls == [{"api_key": "pc-test-secret"}]

    monkeypatch.delenv("PINECONE_API_KEY", raising=False)
    with pytest.raises(RuntimeError) as missing_key:
        config_module.get_vector_client()
    assert "PINECONE_API_KEY" in str(missing_key.value)
    assert "pc-test-secret" not in str(missing_key.value)


def test_P4a_fake_embeddings_are_deterministic_and_64_dims() -> None:
    embeddings = fake_embeddings()
    first, second, third = embeddings.embed_documents(
        ["delivery fee", "delivery fee", "refund policy"]
    )

    assert len(first) == 64
    assert first == second
    assert first != third
    assert embeddings.embed_query("delivery fee") == first

    client = memory_pinecone()
    assert client.has_index("idx") is False
    client.create_index(name="idx", dimension=3)
    assert client.has_index("idx") is True

    index = client.Index("idx")
    index.upsert(
        [
            {
                "id": "v1",
                "values": [1.0, 0.0, 0.0],
                "metadata": {"text": "hello"},
            }
        ],
        namespace="ns",
    )
    result = index.query(vector=[1.0, 0.0, 0.0], top_k=3, namespace="ns")

    assert result.matches[0].metadata["text"] == "hello"
    assert result.matches[0].score == pytest.approx(1.0)


def test_P5a_gitignore_ignores_db_and_has_no_qdrant_folder() -> None:
    gitignore = Path(__file__).resolve().parent.parent / ".gitignore"
    lines = [line.strip() for line in gitignore.read_text(encoding="utf-8").splitlines()]

    assert "db/" in lines
    assert all("qdrant_data" not in line for line in lines if not line.startswith("#"))
