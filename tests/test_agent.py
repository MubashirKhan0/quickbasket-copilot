import json
from pathlib import Path

from langchain_core.messages import SystemMessage
from langgraph.types import Command

from copilot.agent import SYSTEM_PROMPT, TOOL_NAMES, build_agent
from copilot.cli import run_chat
from copilot.logs import read_log_events, summarize_logs
from copilot.store import Store
from tests.fakes import FakeChatModel

TODAY = "2026-12-21"
THREAD = "thread-test-1"


def _store() -> Store:
    return Store(today=TODAY)


def _invoke(agent, thread_id: str = THREAD):
    return agent.invoke(
        {"messages": [{"role": "user", "content": "Help with a QuickBasket order"}]},
        config={"configurable": {"thread_id": thread_id}},
    )


def _tool_messages(result) -> list:
    return [message for message in result["messages"] if message.type == "tool"]


def _call(agent, tmp_path: Path, script: list, thread_id: str = THREAD):
    model = FakeChatModel(script)
    agent_instance = build_agent(model, agent, log_path=tmp_path / "copilot.jsonl")
    result = _invoke(agent_instance, thread_id=thread_id)
    return result, model, agent_instance


def _resume_refund_approvals(
    agent_instance, result, thread_id: str = THREAD
):
    """Approve any pending refund approval interrupt and finish the run."""
    while result.get("__interrupt__"):
        interrupt_value = result["__interrupt__"][0].value
        action_requests = interrupt_value.get("action_requests", [])
        if not action_requests:
            break
        decisions = []
        for request in action_requests:
            if request.get("name") != "issue_refund":
                raise AssertionError(f"Unexpected approval request: {request}")
            decisions.append({"type": "approve"})
        result = agent_instance.invoke(
            Command(resume={"decisions": decisions}),
            config={"configurable": {"thread_id": thread_id}},
        )
    return result


# ---------------------------------------------------------------------------
# R24: exactly five tools with clear results
# ---------------------------------------------------------------------------

def test_R24a_exactly_five_tools_with_descriptions(tmp_path: Path) -> None:
    assert TOOL_NAMES == [
        "get_order",
        "find_products",
        "check_refund",
        "issue_refund",
        "create_ticket",
    ]
    model = FakeChatModel(["ok"])
    agent = build_agent(model, _store(), log_path=tmp_path / "copilot.jsonl")

    tools_by_name = agent.nodes["tools"].bound.tools_by_name
    assert list(TOOL_NAMES) == sorted(TOOL_NAMES, key=list(TOOL_NAMES).index)
    assert set(tools_by_name.keys()) == set(TOOL_NAMES)
    assert len(tools_by_name) == 5
    for name in TOOL_NAMES:
        description = tools_by_name[name].description
        assert isinstance(description, str) and len(description.strip()) > 20


def test_R24b_get_order_tool_returns_masked_order(tmp_path: Path) -> None:
    store = _store()
    result, model, _ = _call(
        store,
        tmp_path,
        [
            {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
            "Order QB-1001 is delivered.",
        ],
    )

    tool_result = _tool_messages(result)[0]
    payload = json.loads(tool_result.content)
    assert payload["order_id"] == "QB-1001"
    assert payload["status"] == "delivered"
    assert payload["customer_name"] == "Ayesha Siddiqui"
    assert payload["phone"] == "0300-*****67"
    assert "1234567" not in payload["phone"]

    second_model_call = model.received_messages[1]
    tool_messages = [message for message in second_model_call if message.type == "tool"]
    assert len(tool_messages) == 1
    assert "QB-1001" in tool_messages[0].content
    assert "0300-1234567" not in tool_messages[0].content


def test_R24c_find_products_tool_returns_matching_product(tmp_path: Path) -> None:
    store = _store()
    result, _, _ = _call(
        store,
        tmp_path,
        [
            {"tool_call": {"name": "find_products", "args": {"query": "banana"}}},
            "Bananas are available.",
        ],
    )

    payload = json.loads(_tool_messages(result)[0].content)
    assert isinstance(payload, list)
    assert len(payload) >= 1
    banana = next(item for item in payload if "banana" in item["name"].lower())
    assert banana["price"] == 220
    assert banana["in_stock"] is True


def test_R24d_check_refund_tool_returns_eligibility_and_amount(tmp_path: Path) -> None:
    store = _store()
    result, _, _ = _call(
        store,
        tmp_path,
        [
            {
                "tool_call": {
                    "name": "check_refund",
                    "args": {
                        "order_id": "QB-1003",
                        "sku": "E-401",
                        "reason": "damaged",
                    },
                }
            },
            "Eligible for Rs 6500.",
        ],
    )

    payload = json.loads(_tool_messages(result)[0].content)
    assert payload["eligible"] is True
    assert payload["amount"] == 6500
    assert isinstance(payload["message"], str) and payload["message"]
    assert store.list_refunds() == []


def test_R24e_issue_refund_tool_records_refund(tmp_path: Path) -> None:
    store = _store()
    result, _, agent_instance = _call(
        store,
        tmp_path,
        [
            {
                "tool_call": {
                    "name": "check_refund",
                    "args": {
                        "order_id": "QB-1003",
                        "sku": "E-401",
                        "reason": "damaged",
                    },
                }
            },
            {
                "tool_call": {
                    "name": "issue_refund",
                    "args": {
                        "order_id": "QB-1003",
                        "sku": "E-401",
                        "reason": "damaged",
                    },
                }
            },
            "Refund RF-0001 for Rs 6500 is issued.",
        ],
    )
    result = _resume_refund_approvals(agent_instance, result)

    tool_messages = _tool_messages(result)
    assert len(tool_messages) == 2
    check_payload = json.loads(tool_messages[0].content)
    assert check_payload["eligible"] is True

    issue_payload = json.loads(tool_messages[1].content)
    assert issue_payload["ok"] is True
    assert issue_payload["refund_id"] == "RF-0001"
    assert issue_payload["amount"] == 6500

    refunds = store.list_refunds()
    assert len(refunds) == 1
    assert refunds[0]["refund_id"] == "RF-0001"
    assert refunds[0]["amount"] == 6500
    assert refunds[0]["order_id"] == "QB-1003"
    assert refunds[0]["sku"] == "E-401"
    assert refunds[0]["reason"] == "damaged"


def test_R24f_create_ticket_tool_returns_ticket_number(tmp_path: Path) -> None:
    store = _store()
    result, _, _ = _call(
        store,
        tmp_path,
        [
            {
                "tool_call": {
                    "name": "create_ticket",
                    "args": {
                        "summary": "Parcel has not arrived yet",
                        "category": "delivery_problem",
                        "priority": "high",
                    },
                }
            },
            "Ticket created.",
        ],
    )

    payload = json.loads(_tool_messages(result)[0].content)
    assert payload["ok"] is True
    assert payload["ticket_id"] == "T-0001"
    tickets = store.list_tickets()
    assert len(tickets) == 1
    assert tickets[0]["ticket_id"] == "T-0001"


# ---------------------------------------------------------------------------
# R25: policies and behaviour rules in the instructions
# ---------------------------------------------------------------------------

def test_R25a_instructions_include_store_policies(tmp_path: Path) -> None:
    policies_path = Path(__file__).resolve().parent.parent / "data" / "policies.md"
    policies_text = policies_path.read_text(encoding="utf-8").strip()

    model = FakeChatModel(["Hello"])
    agent = build_agent(model, _store(), log_path=tmp_path / "copilot.jsonl")
    _invoke(agent)

    first_call = model.received_messages[0]
    system_messages = [message for message in first_call if isinstance(message, SystemMessage)]
    assert len(system_messages) == 1
    instructions = system_messages[0].content
    assert isinstance(instructions, str)
    assert policies_text in instructions
    assert getattr(agent, "system_prompt", None) == SYSTEM_PROMPT
    assert policies_text in SYSTEM_PROMPT
    for section in ("Delivery", "Payment", "Cancelling an order", "Refunds", "Support"):
        assert section in instructions


def test_R25b_instructions_include_behaviour_rules(tmp_path: Path) -> None:
    model = FakeChatModel(["Hello"])
    agent = build_agent(model, _store(), log_path=tmp_path / "copilot.jsonl")
    _invoke(agent)

    first_call = model.received_messages[0]
    instructions = next(
        message.content for message in first_call if isinstance(message, SystemMessage)
    )
    lower = instructions.lower()

    assert "use tools" in lower and "order" in lower
    assert "never invent" in lower or "do not invent" in lower
    assert "check" in lower and "refund" in lower and "before" in lower
    assert "english" in lower and "urdu" in lower and "roman urdu" in lower
    assert "quickbasket" in lower and ("unrelated" in lower or "only" in lower)
    assert "ticket" in lower
    assert "polite" in lower and "clear" in lower


# ---------------------------------------------------------------------------
# R29-a: agent uses the passed fake model only
# ---------------------------------------------------------------------------

def test_R29a_agent_uses_passed_fake_model(tmp_path: Path) -> None:
    model = FakeChatModel(["Reply from the passed fake model."])
    store = _store()
    agent = build_agent(model, store, log_path=tmp_path / "copilot.jsonl")

    result = _invoke(agent)

    assert result["messages"][-1].content == "Reply from the passed fake model."
    assert len(model.received_messages) == 1
    human_messages = [
        message for message in model.received_messages[0] if message.type == "human"
    ]
    assert human_messages[-1].content == "Help with a QuickBasket order"


# ---------------------------------------------------------------------------
# R32-a: invalid tool inputs return safe validation results with no mutation
# ---------------------------------------------------------------------------

def test_R32a_invalid_tool_input_returns_validation_result_without_mutation(
    tmp_path: Path,
) -> None:
    store = _store()
    calls = [
        {"name": "get_order", "args": {}},
        {"name": "get_order", "args": {"order_id": "not-an-order"}},
        {"name": "get_order", "args": {"order_id": "   "}},
        {"name": "find_products", "args": {"query": "   "}},
        {"name": "check_refund", "args": {"order_id": "QB-1003", "sku": "", "reason": "damaged"}},
        {
            "name": "check_refund",
            "args": {"order_id": "QB-1003", "sku": "E-401", "reason": "made_up_reason"},
        },
        {
            "name": "issue_refund",
            "args": {"order_id": "QB-1003", "sku": "E-401", "reason": "damaged"},
        },
        {
            "name": "create_ticket",
            "args": {"summary": "   ", "category": "other", "priority": "normal"},
        },
        {
            "name": "create_ticket",
            "args": {"summary": "Need help", "category": "not_a_category", "priority": "normal"},
        },
        {
            "name": "create_ticket",
            "args": {"summary": "Need help", "category": "other", "priority": "urgent", "order_id": "bad"},
        },
    ]
    script = [{"tool_call": call} for call in calls] + ["All done."]

    result, _, agent_instance = _call(store, tmp_path, script)
    result = _resume_refund_approvals(agent_instance, result)

    tool_messages = _tool_messages(result)
    assert len(tool_messages) == len(calls)
    for message in tool_messages:
        content = message.content
        assert "validation" in content.lower() or "invalid" in content.lower() or "required" in content.lower() or "error" in content.lower()
        assert "Traceback" not in content

    # Refund and ticket creation must not have happened.
    assert store.list_refunds() == []
    assert store.list_tickets() == []

    # A prior valid order lookup still works and does not mutate data.
    assert store.get_order("QB-1001") is not None


# ---------------------------------------------------------------------------
# R31, R35: thread IDs, actors and message/tool logging
# ---------------------------------------------------------------------------

def test_R31a_chat_id_is_unique_and_shared_across_logs(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()
    model = FakeChatModel(
        [
            {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
            "Order QB-1001 is delivered.",
        ]
    )
    agent = build_agent(model, store, log_path=log_path)
    _invoke(agent, thread_id="chat-abc-123")

    events = read_log_events(log_path)
    assert [event["event"] for event in events] == [
        "message_in",
        "tool_call",
        "message_out",
    ]
    for event in events:
        assert event["thread_id"] == "chat-abc-123"

    other_log = tmp_path / "other.jsonl"
    other_model = FakeChatModel(["Hello"])
    other_agent = build_agent(other_model, _store(), log_path=other_log)
    _invoke(other_agent, thread_id="chat-xyz-789")
    other_events = read_log_events(other_log)
    assert other_events
    assert all(event["thread_id"] == "chat-xyz-789" for event in other_events)
    assert {event["thread_id"] for event in events}.isdisjoint(
        {event["thread_id"] for event in other_events}
    )


def test_R33a_issue_refund_requires_eligible_check_first(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()
    result, _, agent_instance = _call(
        store,
        tmp_path,
        [
            {
                "tool_call": {
                    "name": "issue_refund",
                    "args": {
                        "order_id": "QB-1003",
                        "sku": "E-401",
                        "reason": "damaged",
                    },
                }
            },
            "Sorry, the refund was blocked. I can create a ticket for you.",
        ],
    )
    result = _resume_refund_approvals(agent_instance, result)

    payload = json.loads(_tool_messages(result)[0].content)
    assert payload["ok"] is False
    assert "check_refund" in payload["error"]
    assert store.list_refunds() == []

    events = read_log_events(log_path)
    tool_events = [event for event in events if event["event"] == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0]["tool"] == "issue_refund"
    assert tool_events[0]["ok"] is False
    assert summarize_logs(log_path)["tool_errors"] == 1


def test_R33b_refused_refund_is_not_claimed_and_logged_false(
    tmp_path: Path, monkeypatch
) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()

    def refuse_refund(order_id: str, sku: str, reason: str) -> dict:
        return {"ok": False, "error": "Store refused to issue the refund."}

    monkeypatch.setattr(store, "issue_refund", refuse_refund)
    model = FakeChatModel(
        [
            {
                "tool_call": {
                    "name": "check_refund",
                    "args": {
                        "order_id": "QB-1003",
                        "sku": "E-401",
                        "reason": "damaged",
                    },
                }
            },
            {
                "tool_call": {
                    "name": "issue_refund",
                    "args": {
                        "order_id": "QB-1003",
                        "sku": "E-401",
                        "reason": "damaged",
                    },
                }
            },
            "Sorry, the refund could not be issued.",
        ]
    )
    agent = build_agent(model, store, log_path=log_path)
    result = _invoke(agent)
    result = _resume_refund_approvals(agent, result)

    tool_messages = _tool_messages(result)
    check_payload = json.loads(tool_messages[0].content)
    assert check_payload["eligible"] is True
    issue_payload = json.loads(tool_messages[1].content)
    assert issue_payload["ok"] is False
    assert "refused" in issue_payload["error"].lower()
    assert store.list_refunds() == []
    assert result["messages"][-1].content == "Sorry, the refund could not be issued."

    events = read_log_events(log_path)
    tool_events = [event for event in events if event["event"] == "tool_call"]
    issue_events = [event for event in tool_events if event["tool"] == "issue_refund"]
    assert len(issue_events) == 1
    assert issue_events[0]["ok"] is False
    assert summarize_logs(log_path)["tool_errors"] == 1


def test_R35a_message_logs_include_correct_actor(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()
    model = FakeChatModel(
        [
            {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
            "Order QB-1001 is delivered.",
        ]
    )
    agent = build_agent(model, store, log_path=log_path)
    _invoke(agent, thread_id="thread-actor-1")

    events = read_log_events(log_path)
    incoming = [event for event in events if event["event"] == "message_in"]
    outgoing = [event for event in events if event["event"] == "message_out"]
    assert len(incoming) == 1
    assert len(outgoing) == 1
    assert incoming[0]["actor"] == "staff"
    assert incoming[0]["thread_id"] == "thread-actor-1"
    assert outgoing[0]["actor"] == "assistant"
    assert outgoing[0]["thread_id"] == "thread-actor-1"
    assert "actor" not in incoming[0] or incoming[0]["actor"] != incoming[0]["thread_id"]


# ---------------------------------------------------------------------------
# R26: chat memory and isolation
# ---------------------------------------------------------------------------

def _contents(messages) -> list[str]:
    result = []
    for message in messages:
        if message.type in ("human", "ai"):
            result.append(f"{message.type}:{message.content}")
    return result


def test_R26a_same_chat_keeps_earlier_messages(tmp_path: Path) -> None:
    model = FakeChatModel(["First reply about QB-1001.", "Second reply."])
    agent = build_agent(model, _store(), log_path=tmp_path / "copilot.jsonl")

    first = agent.invoke(
        {"messages": [{"role": "user", "content": "My order is QB-1001"}]},
        config={"configurable": {"thread_id": "thread-memory-same"}},
    )
    second = agent.invoke(
        {"messages": [{"role": "user", "content": "What order did I mention?"}]},
        config={"configurable": {"thread_id": "thread-memory-same"}},
    )

    assert first["messages"][-1].content == "First reply about QB-1001."
    assert second["messages"][-1].content == "Second reply."

    second_call_messages = model.received_messages[1]
    received = _contents(second_call_messages)
    assert "human:My order is QB-1001" in received
    assert "ai:First reply about QB-1001." in received
    assert "human:What order did I mention?" in received
    assert received.index("human:My order is QB-1001") < received.index(
        "human:What order did I mention?"
    )


def test_R26b_different_chat_has_no_earlier_messages(tmp_path: Path) -> None:
    model = FakeChatModel(["Reply for chat one.", "Reply for chat two."])
    agent = build_agent(model, _store(), log_path=tmp_path / "copilot.jsonl")

    agent.invoke(
        {"messages": [{"role": "user", "content": "Earlier secret from chat one"}]},
        config={"configurable": {"thread_id": "thread-memory-one"}},
    )
    agent.invoke(
        {"messages": [{"role": "user", "content": "Fresh question in chat two"}]},
        config={"configurable": {"thread_id": "thread-memory-two"}},
    )

    second_chat_messages = model.received_messages[1]
    received = _contents(second_chat_messages)
    assert received == ["human:Fresh question in chat two"]
    assert "human:Earlier secret from chat one" not in received
    assert "ai:Reply for chat one." not in received


def test_R26c_separate_agents_do_not_share_history(tmp_path: Path) -> None:
    model_one = FakeChatModel(["Agent one reply.", "Agent one second reply."])
    model_two = FakeChatModel(["Agent two reply."])
    agent_one = build_agent(model_one, _store(), log_path=tmp_path / "one.jsonl")
    agent_two = build_agent(model_two, _store(), log_path=tmp_path / "two.jsonl")

    agent_one.invoke(
        {"messages": [{"role": "user", "content": "Only for agent one"}]},
        config={"configurable": {"thread_id": "same-thread-id"}},
    )
    agent_one.invoke(
        {"messages": [{"role": "user", "content": "Agent one follow up"}]},
        config={"configurable": {"thread_id": "same-thread-id"}},
    )
    agent_two.invoke(
        {"messages": [{"role": "user", "content": "Only for agent two"}]},
        config={"configurable": {"thread_id": "same-thread-id"}},
    )

    agent_one_second_received = _contents(model_one.received_messages[1])
    assert "human:Only for agent one" in agent_one_second_received
    assert "human:Agent one follow up" in agent_one_second_received
    assert "human:Only for agent two" not in agent_one_second_received

    agent_two_received = _contents(model_two.received_messages[0])
    assert agent_two_received == ["human:Only for agent two"]
    assert "human:Only for agent one" not in agent_two_received
    assert "ai:Agent one reply." not in agent_two_received


# ---------------------------------------------------------------------------
# R28, R34: tool failures are caught safely and never claim success
# ---------------------------------------------------------------------------

def test_R28a_tool_error_is_caught_and_logged(tmp_path: Path, monkeypatch) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()

    def broken_get_order(order_id: str):
        raise RuntimeError("database connection lost")

    monkeypatch.setattr(store, "get_order", broken_get_order)
    model = FakeChatModel(
        [
            {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
            "Sorry, I could not check that order. I can create a ticket for you.",
        ]
    )
    agent = build_agent(model, store, log_path=log_path)
    result = _invoke(agent, thread_id="thread-r28a")

    assert result["messages"][-1].content.startswith("Sorry, I could not check")
    tool_messages = _tool_messages(result)
    assert len(tool_messages) == 1
    failure_content = tool_messages[0].content
    assert "failed" in failure_content.lower() or "error" in failure_content.lower()
    assert "database connection lost" not in failure_content

    # The model receives the tool failure result on its second call.
    second_call = model.received_messages[1]
    second_tool_messages = [message for message in second_call if message.type == "tool"]
    assert len(second_tool_messages) == 1
    assert second_tool_messages[0].content == failure_content

    events = read_log_events(log_path)
    tool_events = [event for event in events if event["event"] == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0]["tool"] == "get_order"
    assert tool_events[0]["ok"] is False
    assert tool_events[0]["ms"] >= 0
    assert summary_errors_ok(log_path)


def summary_errors_ok(log_path: Path) -> bool:
    summary = summarize_logs(log_path)
    return summary["tool_errors"] == 1


def test_R28b_chat_continues_after_tool_error(tmp_path: Path, monkeypatch) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()

    def broken_get_order(order_id: str):
        raise RuntimeError("store unavailable")

    monkeypatch.setattr(store, "get_order", broken_get_order)
    model = FakeChatModel(
        [
            {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
            "Sorry, that lookup failed. Shall I create a ticket?",
            {
                "tool_call": {
                    "name": "create_ticket",
                    "args": {
                        "summary": "Order lookup failed for QB-1001",
                        "category": "order_status",
                        "priority": "normal",
                    },
                }
            },
            "Ticket T-0001 has been created.",
        ]
    )
    agent = build_agent(model, store, log_path=log_path)

    first = agent.invoke(
        {"messages": [{"role": "user", "content": "Where is QB-1001?"}]},
        config={"configurable": {"thread_id": "thread-r28b"}},
    )
    second = agent.invoke(
        {"messages": [{"role": "user", "content": "Yes, please create the ticket."}]},
        config={"configurable": {"thread_id": "thread-r28b"}},
    )

    assert first["messages"][-1].content.startswith("Sorry, that lookup failed")
    assert second["messages"][-1].content == "Ticket T-0001 has been created."
    tickets = store.list_tickets()
    assert len(tickets) == 1
    assert tickets[0]["ticket_id"] == "T-0001"

    summary = summarize_logs(log_path)
    assert summary["tool_calls"] == 2
    assert summary["tool_errors"] == 1
    tool_events = [event for event in read_log_events(log_path) if event["event"] == "tool_call"]
    by_tool = {event["tool"]: event for event in tool_events}
    assert by_tool["get_order"]["ok"] is False
    assert by_tool["create_ticket"]["ok"] is True


def test_R34a_ticket_failure_is_reported_and_chat_continues(
    tmp_path: Path, monkeypatch
) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()

    def broken_create_ticket(summary: str, category: str, priority: str, order_id=None):
        raise RuntimeError("ticket service is down")

    monkeypatch.setattr(store, "create_ticket", broken_create_ticket)
    model = FakeChatModel(
        [
            {
                "tool_call": {
                    "name": "create_ticket",
                    "args": {
                        "summary": "Customer needs a call back",
                        "category": "complaint",
                        "priority": "high",
                    },
                }
            },
            "Sorry, ticket creation failed. I can still help with your question.",
            "I am still here to help.",
        ]
    )
    agent = build_agent(model, store, log_path=log_path)

    first = agent.invoke(
        {"messages": [{"role": "user", "content": "Please make a ticket"}]},
        config={"configurable": {"thread_id": "thread-r34a"}},
    )

    tool_messages = _tool_messages(first)
    assert len(tool_messages) == 1
    failure_content = tool_messages[0].content.lower()
    assert "ticket" in failure_content
    assert "failed" in failure_content or "could not be created" in failure_content
    assert "T-0001" not in tool_messages[0].content
    assert first["messages"][-1].content.startswith("Sorry, ticket creation failed")
    assert store.list_tickets() == []

    events = read_log_events(log_path)
    tool_events = [event for event in events if event["event"] == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0]["tool"] == "create_ticket"
    assert tool_events[0]["ok"] is False
    assert summarize_logs(log_path)["tool_errors"] == 1

    # The chat continues with the next message.
    second = agent.invoke(
        {"messages": [{"role": "user", "content": "Can you still answer a product question?"}]},
        config={"configurable": {"thread_id": "thread-r34a"}},
    )
    assert second["messages"][-1].content == "I am still here to help."

    # A ticket tool that returns an error result (not only an exception) is logged ok false.
    store2 = _store()

    def refusing_create_ticket(summary: str, category: str, priority: str, order_id=None):
        return {"ok": False, "error": "Tickets are unavailable right now."}

    monkeypatch.setattr(store2, "create_ticket", refusing_create_ticket)
    log2 = tmp_path / "copilot2.jsonl"
    model2 = FakeChatModel(
        [
            {
                "tool_call": {
                    "name": "create_ticket",
                    "args": {
                        "summary": "Customer needs a call back",
                        "category": "complaint",
                        "priority": "high",
                    },
                }
            },
            "Sorry, ticket creation failed because tickets are unavailable.",
        ]
    )
    agent2 = build_agent(model2, store2, log_path=log2)
    result2 = agent2.invoke(
        {"messages": [{"role": "user", "content": "Please make a ticket"}]},
        config={"configurable": {"thread_id": "thread-r34a-second"}},
    )
    refusal = json.loads(_tool_messages(result2)[0].content)
    assert refusal["ok"] is False
    assert "ticket_id" not in refusal
    tool_events2 = [event for event in read_log_events(log2) if event["event"] == "tool_call"]
    assert tool_events2[0]["ok"] is False


# ---------------------------------------------------------------------------
# R27, R30, R31: terminal staff chat loop
# ---------------------------------------------------------------------------

class ScriptedInput:
    def __init__(self, values: list[str]) -> None:
        self._values = iter(values)
        self.prompts: list[str] = []

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        try:
            return next(self._values)
        except StopIteration:
            raise EOFError from None


def _chat_outputs(lines: list[str]) -> str:
    return "\n".join(lines)


def test_R27a_tool_activity_shown_before_final_reply(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    model = FakeChatModel(
        [
            {"tool_call": {"name": "get_order", "args": {"order_id": "QB-1001"}}},
            "Final reply: order QB-1001 is delivered.",
        ]
    )
    inputs = ScriptedInput(["Where is order QB-1001?", "exit"])
    outputs: list[str] = []

    run_chat(model, _store(), log_path=log_path, input_fn=inputs, output_fn=outputs.append)

    tool_indices = [
        index
        for index, line in enumerate(outputs)
        if "[tool]" in line and "get_order" in line
    ]
    reply_indices = [
        index
        for index, line in enumerate(outputs)
        if "Final reply: order QB-1001 is delivered." in line
    ]
    assert len(tool_indices) == 1
    assert len(reply_indices) == 1
    assert tool_indices[0] < reply_indices[0]

    full_text = _chat_outputs(outputs)
    assert full_text.count("Final reply: order QB-1001 is delivered.") == 1
    # Raw tool result data must not be printed to the terminal.
    assert "Ayesha Siddiqui" not in full_text
    assert "0300-*****67" not in full_text
    assert len(model.received_messages) == 2


def test_R27b_new_starts_fresh_chat(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    model = FakeChatModel(["First chat reply.", "Fresh second chat reply."])
    inputs = ScriptedInput(
        ["Remember this secret: order QB-1001", "new", "What did I say before?", "exit"]
    )
    outputs: list[str] = []

    run_chat(model, _store(), log_path=log_path, input_fn=inputs, output_fn=outputs.append)

    assert any("Started a new chat." in line for line in outputs)
    assert len(model.received_messages) == 2
    second_chat_messages = _contents(model.received_messages[1])
    assert second_chat_messages == ["human:What did I say before?"]
    assert "First chat reply." not in second_chat_messages
    assert _chat_outputs(outputs).count("Fresh second chat reply.") == 1


def test_R27c_exit_stops_chat_without_model_call(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    model = FakeChatModel([])
    inputs = ScriptedInput(["", "   ", " ExIt "])
    outputs: list[str] = []

    run_chat(model, _store(), log_path=log_path, input_fn=inputs, output_fn=outputs.append)

    assert model.received_messages == []
    assert not log_path.exists() or read_log_events(log_path) == []


def test_R30a_chat_is_staff_operated_context_and_reply(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    model = FakeChatModel(["Prepared reply for the staff member."])
    inputs = ScriptedInput(["Customer asks where order QB-1001 is", "exit"])
    outputs: list[str] = []

    run_chat(model, _store(), log_path=log_path, input_fn=inputs, output_fn=outputs.append)

    text = _chat_outputs(outputs)
    lower = text.lower()
    assert "staff" in lower
    assert "does not message customers directly" in lower
    assert "Prepared reply for the staff member." in text
    assert "sent to customer" not in lower

    system_message = next(
        message
        for message in model.received_messages[0]
        if isinstance(message, SystemMessage)
    )
    instructions = system_message.content.lower()
    assert "staff-operated" in instructions
    assert "for the staff member" in instructions
    assert "do not message customers directly" in instructions

    events = read_log_events(log_path)
    message_in = next(event for event in events if event["event"] == "message_in")
    message_out = next(event for event in events if event["event"] == "message_out")
    assert message_in["actor"] == "staff"
    assert message_out["actor"] == "assistant"


def test_R31b_new_chat_gets_new_id_and_no_history(tmp_path: Path) -> None:
    log_path = tmp_path / "copilot.jsonl"
    store = _store()
    model = FakeChatModel(
        [
            {
                "tool_call": {
                    "name": "create_ticket",
                    "args": {
                        "summary": "Customer needs a callback",
                        "category": "complaint",
                        "priority": "normal",
                    },
                }
            },
            "Ticket T-0001 created for the first chat.",
            "Second chat reply.",
        ]
    )
    inputs = ScriptedInput(
        ["Please create a ticket", "new", "Second chat question", "exit"]
    )
    outputs: list[str] = []

    run_chat(model, store, log_path=log_path, input_fn=inputs, output_fn=outputs.append)

    events = read_log_events(log_path)
    incoming = [event for event in events if event["event"] == "message_in"]
    assert len(incoming) == 2
    first_id = incoming[0]["thread_id"]
    second_id = incoming[1]["thread_id"]
    assert isinstance(first_id, str) and first_id
    assert isinstance(second_id, str) and second_id
    assert first_id != second_id

    first_chat_events = [event for event in events if event.get("thread_id") == first_id]
    second_chat_events = [event for event in events if event.get("thread_id") == second_id]
    assert {event["event"] for event in first_chat_events} == {
        "message_in",
        "tool_call",
        "message_out",
    }
    assert {event["event"] for event in second_chat_events} == {
        "message_in",
        "message_out",
    }
    assert all(event["thread_id"] == first_id for event in first_chat_events)
    assert all(event["thread_id"] == second_id for event in second_chat_events)

    second_chat_messages = _contents(model.received_messages[-1])
    assert second_chat_messages == ["human:Second chat question"]
    assert "Ticket T-0001 created for the first chat." not in second_chat_messages

    # Starting a new chat keeps store data such as tickets.
    tickets = store.list_tickets()
    assert len(tickets) == 1
    assert tickets[0]["ticket_id"] == "T-0001"
