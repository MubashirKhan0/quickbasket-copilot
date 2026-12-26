from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import ConfigDict, Field, PrivateAttr


def fake_embeddings() -> DeterministicFakeEmbedding:
    """Return deterministic 64-dim fake embeddings for offline tests."""
    return DeterministicFakeEmbedding(size=64)


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise ValueError("Vector dimensions do not match.")
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left)) or 1.0
    right_norm = math.sqrt(sum(value * value for value in right)) or 1.0
    return dot / (left_norm * right_norm)


class FakePineconeIndex:
    """In-memory stand-in for a Pinecone index handle."""

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.namespaces: dict[str, dict[str, dict[str, Any]]] = {}

    def upsert(
        self,
        vectors: list[dict[str, Any]],
        namespace: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        store = self.namespaces.setdefault(namespace or "", {})
        for vector in vectors:
            values = list(vector["values"])
            if len(values) != self.dimension:
                raise ValueError("Vector dimension does not match the index.")
            store[str(vector["id"])] = {
                "id": str(vector["id"]),
                "values": values,
                "metadata": dict(vector.get("metadata") or {}),
            }
        return {"upserted_count": len(vectors)}

    def query(
        self,
        vector: list[float],
        top_k: int = 3,
        namespace: str | None = None,
        include_metadata: bool = True,
        **kwargs: Any,
    ) -> SimpleNamespace:
        store = self.namespaces.get(namespace or "", {})
        matches: list[SimpleNamespace] = []
        for item in store.values():
            score = _cosine(list(vector), item["values"])
            metadata = dict(item["metadata"]) if include_metadata else None
            matches.append(
                SimpleNamespace(id=item["id"], score=score, metadata=metadata)
            )
        matches.sort(key=lambda match: match.score, reverse=True)
        return SimpleNamespace(matches=matches[:top_k])

    def delete(
        self,
        ids: list[str] | None = None,
        delete_all: bool | None = None,
        namespace: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        key = namespace or ""
        if delete_all:
            self.namespaces.pop(key, None)
        elif ids:
            store = self.namespaces.get(key, {})
            for vector_id in ids:
                store.pop(str(vector_id), None)
        return {}

    def describe_index_stats(self) -> SimpleNamespace:
        namespaces = {
            name: SimpleNamespace(vector_count=len(vectors))
            for name, vectors in self.namespaces.items()
        }
        return SimpleNamespace(namespaces=namespaces)


class FakePineconeClient:
    """In-memory Pinecone-compatible client; set fail_with to simulate outages."""

    def __init__(self) -> None:
        self._indexes: dict[str, FakePineconeIndex] = {}
        self.created: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.fail_with: str | None = None

    def _check_failure(self) -> None:
        if self.fail_with:
            raise RuntimeError(self.fail_with)

    def has_index(self, name: str) -> bool:
        self._check_failure()
        return name in self._indexes

    def create_index(
        self,
        name: str,
        dimension: int,
        metric: str = "cosine",
        spec: Any = None,
        **kwargs: Any,
    ) -> SimpleNamespace:
        self._check_failure()
        self._indexes[name] = FakePineconeIndex(dimension=int(dimension))
        self.created.append(
            {"name": name, "dimension": int(dimension), "metric": metric, "spec": spec}
        )
        return self.describe_index(name)

    def describe_index(self, name: str) -> SimpleNamespace:
        self._check_failure()
        index = self._indexes.get(name)
        if index is None:
            raise RuntimeError(f"Index {name!r} not found.")
        return SimpleNamespace(
            name=name,
            dimension=index.dimension,
            metric="cosine",
            host=f"fake-{name}.pinecone.local",
            status=SimpleNamespace(ready=True, state="Ready"),
        )

    def delete_index(self, name: str, **kwargs: Any) -> None:
        self._check_failure()
        self._indexes.pop(name, None)
        self.deleted.append(name)

    def Index(self, name: str = "", host: str = "", **kwargs: Any) -> FakePineconeIndex:
        self._check_failure()
        index = self._indexes.get(name)
        if index is None:
            raise RuntimeError(f"Index {name!r} not found.")
        return index

    def list_indexes(self) -> list[SimpleNamespace]:
        self._check_failure()
        return [self.describe_index(name) for name in self._indexes]


def memory_pinecone() -> FakePineconeClient:
    """Return an empty in-memory Pinecone-compatible client."""
    return FakePineconeClient()


def _message_from_script(item: Any, turn: int) -> AIMessage:
    if isinstance(item, AIMessage):
        return item
    if isinstance(item, str):
        return AIMessage(content=item)
    if isinstance(item, dict):
        if "tool_calls" in item:
            tool_calls = []
            for index, call in enumerate(item["tool_calls"]):
                tool_calls.append(
                    {
                        "name": call["name"],
                        "args": dict(call.get("args", {})),
                        "id": call.get("id") or f"call_{turn}_{index}",
                        "type": "tool_call",
                    }
                )
            return AIMessage(content=item.get("text", ""), tool_calls=tool_calls)
        if "tool_call" in item:
            call = item["tool_call"]
            return AIMessage(
                content=item.get("text", ""),
                tool_calls=[
                    {
                        "name": call["name"],
                        "args": dict(call.get("args", {})),
                        "id": call.get("id") or f"call_{turn}",
                        "type": "tool_call",
                    }
                ],
            )
        if "text" in item:
            return AIMessage(content=item["text"])
    raise ValueError(f"Unsupported scripted reply at position {turn}: {item!r}")


class ScriptedStructuredRunnable(Runnable[Any, Any]):
    """Offline runnable returned by FakeChatModel.with_structured_output."""

    def __init__(self, model: "FakeChatModel", schema: Any) -> None:
        self._model = model
        self._schema = schema

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return self._model._next_structured(self._schema)


class FakeChatModel(BaseChatModel):
    """Offline chat model that returns scripted replies and records inputs."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    script: list[Any] = Field(default_factory=list)
    structured_outputs: list[Any] = Field(default_factory=list)
    received_messages: list[list[BaseMessage]] = Field(default_factory=list)

    _script_index: int = PrivateAttr(default=0)
    _structured_index: int = PrivateAttr(default=0)
    _tool_names: list[str] = PrivateAttr(default_factory=list)

    def __init__(
        self,
        script: list[Any] | None = None,
        structured_outputs: list[Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            script=list(script or []),
            structured_outputs=list(structured_outputs or []),
            **kwargs,
        )

    @property
    def _llm_type(self) -> str:
        return "fake-scripted-chat"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeChatModel":
        names: list[str] = []
        for tool_item in tools or []:
            name = getattr(tool_item, "name", None)
            if name:
                names.append(name)
            elif isinstance(tool_item, dict) and tool_item.get("name"):
                names.append(str(tool_item["name"]))
        self._tool_names = names
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.received_messages.append(list(messages))
        if self._script_index >= len(self.script):
            raise RuntimeError(
                "FakeChatModel script exhausted: no scripted reply left for this call."
            )
        turn = self._script_index
        item = self.script[self._script_index]
        self._script_index += 1
        message = _message_from_script(item, turn)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> ScriptedStructuredRunnable:
        return ScriptedStructuredRunnable(self, schema)

    def _next_structured(self, schema: Any) -> Any:
        if self._structured_index >= len(self.structured_outputs):
            raise RuntimeError(
                "FakeChatModel has no scripted structured output left for this call."
            )
        item = self.structured_outputs[self._structured_index]
        self._structured_index += 1
        if isinstance(schema, type) and isinstance(item, dict):
            return schema(**item)
        return item
