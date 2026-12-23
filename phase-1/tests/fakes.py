from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from pydantic import ConfigDict, Field, PrivateAttr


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
