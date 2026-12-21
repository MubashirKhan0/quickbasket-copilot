from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from tests.fakes import FakeChatModel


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
