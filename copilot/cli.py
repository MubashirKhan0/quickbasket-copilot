from __future__ import annotations

import argparse
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from langgraph.types import Command

from copilot import config as config_module
from copilot.agent import build_agent
from copilot.knowledge import build_index
from copilot.logs import (
    format_event,
    format_summary,
    read_log_events,
    safe_log_event,
    summarize_logs,
)
from copilot.store import Store
from copilot.tickets import (
    TicketDesk,
    approve_refund_ticket,
    reject_refund_ticket,
)
from copilot.triage import triage_message

DEFAULT_LOG_PATH = "logs/copilot.jsonl"
NO_LOG_MESSAGE = "No log file found yet."
CHAT_BANNER = (
    "QuickBasket staff chat. You are support staff: enter the customer's question or "
    "context, and the copilot prepares a reply for you. The copilot does not message "
    "customers directly."
)
CHAT_HELP = "Type 'new' for a new chat, 'exit' to stop."
APPROVAL_PROMPT = "Approve refund? Type approve or reject: "
REJECTION_REASON_PROMPT = "Reason for rejection: "
INVALID_APPROVAL_MESSAGE = "Please type approve or reject."
MISSING_REASON_MESSAGE = "Please enter a reason for rejection."


def new_thread_id() -> str:
    """Return a unique, non-empty chat thread ID."""
    return uuid.uuid4().hex


def get_model() -> Any:
    """Load the configured chat model (kept as a CLI-level seam for tests)."""
    return config_module.get_model()


def get_embeddings() -> Any:
    """Load the configured embeddings model (CLI-level seam for tests)."""
    return config_module.get_embeddings()


def get_vector_client() -> Any:
    """Load the configured Pinecone client (CLI-level seam for tests)."""
    return config_module.get_vector_client()


def run_rebuild_index(
    folder: str = "data/help",
    output_fn: Callable[[str], Any] | None = None,
) -> int:
    """Rebuild the help center search index and print page and chunk counts."""
    if output_fn is None:
        output_fn = print
    try:
        embeddings = get_embeddings()
        client = get_vector_client()
        settings = config_module.get_pinecone_settings()
        result = build_index(
            client,
            embeddings,
            collection=settings["namespace"],
            folder=folder,
        )
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Rebuild failed: {type(exc).__name__}: {exc}")
        return 1
    output_fn(f"Pages: {result['pages']}")
    output_fn(f"Chunks: {result['chunks']}")
    return 0


def get_desk() -> TicketDesk:
    """Load the SQLite ticket desk from the DB_PATH setting."""
    return TicketDesk(db_path=config_module.get_db_path())


def get_store() -> Store:
    """Load the store with SQLite persistence from settings."""
    return Store(today=config_module.store_today(), db_path=config_module.get_db_path())


def _resolve_log_path(log_path: str | Path | None) -> str | Path:
    return DEFAULT_LOG_PATH if log_path is None else log_path


def _log_ticket_updated(
    log_path: str | Path | None,
    ticket_id: str,
    status: str,
    customer_id: str | None,
) -> None:
    fields: dict[str, Any] = {"ticket_id": ticket_id, "status": status}
    if customer_id:
        fields["customer_id"] = customer_id
    safe_log_event(_resolve_log_path(log_path), "ticket_updated", **fields)


def run_staff_tickets(
    desk: TicketDesk | None = None,
    output_fn: Callable[[str], Any] = print,
) -> int:
    """List open tickets, urgent first, then oldest first."""
    try:
        current_desk = desk if desk is not None else get_desk()
        tickets = current_desk.open_tickets()
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Error: {exc}")
        return 1
    if not tickets:
        output_fn("No open tickets.")
        return 0
    for ticket in tickets:
        output_fn(
            f"{ticket['ticket_id']} | {ticket['priority']} | {ticket['status']} | "
            f"{ticket['customer_id']} | {ticket['reason']} | {ticket['summary']}"
        )
    return 0


def run_staff_ticket(
    ticket_id: str,
    desk: TicketDesk | None = None,
    output_fn: Callable[[str], Any] = print,
) -> int:
    """Print every stored detail of one ticket."""
    try:
        current_desk = desk if desk is not None else get_desk()
        ticket = current_desk.get(ticket_id)
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Error: {exc}")
        return 1
    if not isinstance(ticket, dict):
        output_fn("Error: Ticket not found.")
        return 1
    output_fn(f"Ticket: {ticket['ticket_id']}")
    output_fn(f"Customer: {ticket['customer_id']}")
    output_fn(f"Status: {ticket['status']}")
    output_fn(f"Priority: {ticket['priority']}")
    output_fn(f"Category: {ticket['category']}")
    output_fn(f"Reason: {ticket['reason']}")
    output_fn(f"Order: {ticket['order_id'] or '-'}")
    output_fn(f"Summary: {ticket['summary']}")
    output_fn(f"Chat summary: {ticket['chat_summary']}")
    output_fn(f"Staff reply: {ticket['staff_reply']}")
    output_fn(f"Internal note: {ticket['internal_note']}")
    output_fn(f"Created: {ticket['created_at']}")
    output_fn(f"Updated: {ticket['updated_at']}")
    refund = ticket.get("refund")
    if isinstance(refund, dict):
        output_fn(f"Refund SKU: {refund.get('sku', '')}")
        output_fn(f"Refund amount: Rs {refund.get('amount', 0)}")
        output_fn(f"Refund reason: {refund.get('refund_reason', '')}")
    return 0


def run_staff_reply(
    ticket_id: str,
    text: str,
    desk: TicketDesk | None = None,
    log_path: str | Path | None = None,
    output_fn: Callable[[str], Any] = print,
) -> int:
    """Save a masked staff reply and move the ticket to waiting_on_customer."""
    try:
        current_desk = desk if desk is not None else get_desk()
        result = current_desk.reply(ticket_id, text)
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Error: {exc}")
        return 1
    if not isinstance(result, dict) or result.get("ok") is not True:
        error = result.get("error") if isinstance(result, dict) else None
        output_fn(f"Error: {error or 'Could not save the reply.'}")
        return 1
    ticket = current_desk.get(ticket_id)
    customer_id = (
        str(ticket["customer_id"]) if isinstance(ticket, dict) and ticket.get("customer_id") else None
    )
    status = str(ticket.get("status")) if isinstance(ticket, dict) else "waiting_on_customer"
    _log_ticket_updated(log_path, ticket_id, status, customer_id)
    output_fn(f"Reply saved for {ticket_id}. Status: {status}.")
    return 0


def run_staff_status(
    ticket_id: str,
    status: str,
    desk: TicketDesk | None = None,
    log_path: str | Path | None = None,
    output_fn: Callable[[str], Any] = print,
) -> int:
    """Change a ticket status when the T3 status moves allow it."""
    try:
        current_desk = desk if desk is not None else get_desk()
        result = current_desk.set_status(ticket_id, status)
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Error: {exc}")
        return 1
    if not isinstance(result, dict) or result.get("ok") is not True:
        error = result.get("error") if isinstance(result, dict) else None
        output_fn(f"Error: {error or 'Could not change the status.'}")
        return 1
    ticket = current_desk.get(ticket_id)
    customer_id = (
        str(ticket["customer_id"]) if isinstance(ticket, dict) and ticket.get("customer_id") else None
    )
    _log_ticket_updated(log_path, ticket_id, status, customer_id)
    output_fn(f"Status for {ticket_id} changed to {status}.")
    return 0


def run_staff_approve(
    ticket_id: str,
    desk: TicketDesk | None = None,
    store: Store | None = None,
    log_path: str | Path | None = None,
    output_fn: Callable[[str], Any] = print,
) -> int:
    """Approve a refund ticket after checking every refund rule again."""
    try:
        current_desk = desk if desk is not None else get_desk()
        current_store = store if store is not None else get_store()
        result = approve_refund_ticket(current_desk, current_store, ticket_id)
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Error: {exc}")
        return 1
    if not isinstance(result, dict) or result.get("ok") is not True:
        error = result.get("error") if isinstance(result, dict) else None
        output_fn(f"Error: {error or 'Could not approve the refund.'}")
        return 1
    ticket = current_desk.get(ticket_id)
    customer_id = (
        str(ticket["customer_id"]) if isinstance(ticket, dict) and ticket.get("customer_id") else None
    )
    _log_ticket_updated(log_path, ticket_id, "resolved", customer_id)
    refund_id = str(result.get("refund_id") or "")
    amount = int(result.get("amount", 0))
    refund_fields: dict[str, Any] = {
        "refund_id": refund_id,
        "amount": amount,
        "ticket_id": ticket_id,
    }
    if customer_id:
        refund_fields["customer_id"] = customer_id
    safe_log_event(_resolve_log_path(log_path), "refund_paid", **refund_fields)
    output_fn(f"Refund {refund_id} paid: Rs {amount}. Ticket {ticket_id} resolved.")
    return 0


def run_staff_reject(
    ticket_id: str,
    reason: str,
    desk: TicketDesk | None = None,
    log_path: str | Path | None = None,
    output_fn: Callable[[str], Any] = print,
) -> int:
    """Reject a refund ticket with a reason and resolve it."""
    try:
        current_desk = desk if desk is not None else get_desk()
        result = reject_refund_ticket(current_desk, ticket_id, reason)
    except (RuntimeError, ValueError) as exc:
        output_fn(f"Configuration error: {exc}")
        return 1
    except Exception as exc:
        output_fn(f"Error: {exc}")
        return 1
    if not isinstance(result, dict) or result.get("ok") is not True:
        error = result.get("error") if isinstance(result, dict) else None
        output_fn(f"Error: {error or 'Could not reject the refund ticket.'}")
        return 1
    ticket = current_desk.get(ticket_id)
    customer_id = (
        str(ticket["customer_id"]) if isinstance(ticket, dict) and ticket.get("customer_id") else None
    )
    _log_ticket_updated(log_path, ticket_id, "resolved", customer_id)
    output_fn(f"Ticket {ticket_id} rejected and resolved.")
    return 0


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


def _ask_line(
    input_fn: Callable[..., str], prompt: str
) -> str | None:
    try:
        raw = input_fn(prompt)
    except (EOFError, KeyboardInterrupt):
        return None
    if raw is None:
        return None
    return str(raw).strip()


def _collect_rejection_reason(
    input_fn: Callable[..., str], output_fn: Callable[[str], Any]
) -> str | None:
    while True:
        reason = _ask_line(input_fn, REJECTION_REASON_PROMPT)
        if reason is None:
            return None
        if reason:
            return reason
        output_fn(MISSING_REASON_MESSAGE)


def _collect_approval_decisions(
    interrupt_value: Any,
    input_fn: Callable[..., str],
    output_fn: Callable[[str], Any],
) -> list[dict[str, Any]] | None:
    if not isinstance(interrupt_value, dict):
        return None
    action_requests = interrupt_value.get("action_requests") or []
    if not action_requests:
        return None

    decisions: list[dict[str, Any]] = []
    for request in action_requests:
        description = str(request.get("description") or "").strip()
        for line in description.splitlines():
            output_fn(line)
        while True:
            answer = _ask_line(input_fn, APPROVAL_PROMPT)
            if answer is None:
                return None
            normalized = answer.lower()
            if normalized == "approve":
                decisions.append({"type": "approve"})
                break
            if normalized == "reject":
                reason = _collect_rejection_reason(input_fn, output_fn)
                if reason is None:
                    return None
                decisions.append({"type": "reject", "message": reason})
                break
            output_fn(INVALID_APPROVAL_MESSAGE)
    return decisions


def _stream_reply(
    agent: Any,
    message: str,
    thread_id: str,
    log_path: str | Path,
    output_fn: Callable[[str], Any],
    input_fn: Callable[..., str],
) -> bool:
    """Stream one staff turn, handle approval pauses, and print the final reply once."""
    final_reply: str | None = None
    shown_tool_calls: set[str] = set()
    payload: Any = {"messages": [{"role": "user", "content": message}]}
    config = {"configurable": {"thread_id": thread_id}}
    try:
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
                            if isinstance(call, dict):
                                name = call.get("name")
                                call_id = call.get("id")
                            else:
                                name = getattr(call, "name", None)
                                call_id = getattr(call, "id", None)
                            if not name:
                                continue
                            key = str(call_id) if call_id else f"name:{name}"
                            if key in shown_tool_calls:
                                continue
                            shown_tool_calls.add(key)
                            output_fn(f"  [tool] {name}")
            if interrupt_value is None:
                break
            decisions = _collect_approval_decisions(
                interrupt_value, input_fn, output_fn
            )
            if decisions is None:
                return False
            payload = Command(resume={"decisions": decisions})
    except Exception as exc:
        safe_log_event(
            log_path,
            "error",
            thread_id=thread_id,
            where="chat",
            error=f"{type(exc).__name__}: chat run failed",
        )
        output_fn("Copilot: Sorry, something went wrong. Please try again.")
        return True

    output_fn(f"Copilot: {final_reply or ''}")
    return True


def run_chat(
    model: Any,
    store: Store,
    log_path: str | Path = DEFAULT_LOG_PATH,
    input_fn: Callable[..., str] | None = None,
    output_fn: Callable[[str], Any] | None = None,
    checkpointer: Any = None,
) -> None:
    """Run the staff-operated terminal chat: tool steps, one final reply, new/exit."""
    if input_fn is None:
        input_fn = input
    if output_fn is None:
        output_fn = print

    agent = build_agent(model, store, checkpointer=checkpointer, log_path=log_path)
    thread_id = new_thread_id()
    output_fn(CHAT_BANNER)
    output_fn(CHAT_HELP)

    while True:
        try:
            raw = input_fn("Staff: ")
        except (EOFError, KeyboardInterrupt):
            output_fn("")
            break
        if raw is None:
            break
        text = str(raw).strip()
        if not text:
            continue
        command = text.lower()
        if command == "exit":
            output_fn("Goodbye.")
            break
        if command == "new":
            thread_id = new_thread_id()
            output_fn("Started a new chat.")
            continue
        keep_chat = _stream_reply(
            agent, text, thread_id, log_path, output_fn, input_fn
        )
        if not keep_chat:
            break


def run_logs(
    path: str | Path,
    last: int | None = None,
    output_fn: Callable[[str], Any] = print,
) -> None:
    """Print the log summary, or the last N valid events in a readable form."""
    log_path = Path(path)
    if not log_path.is_file():
        output_fn(NO_LOG_MESSAGE)
        return

    if last is None:
        output_fn(format_summary(summarize_logs(log_path)))
        return

    events = read_log_events(log_path)
    selected = events[-last:] if last > 0 else []
    if not selected:
        output_fn("No valid log events yet.")
        return
    for record in selected:
        output_fn(format_event(record))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="copilot",
        description="QuickBasket Support Copilot terminal commands.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    logs_parser = subparsers.add_parser("logs", help="show the log summary or recent lines")
    logs_parser.add_argument(
        "--last",
        type=int,
        default=None,
        metavar="N",
        help="show the last N valid log events",
    )
    logs_parser.add_argument(
        "--log-path",
        default=DEFAULT_LOG_PATH,
        help="path to the JSONL log file (default: logs/copilot.jsonl)",
    )

    chat_parser = subparsers.add_parser("chat", help="start the staff support chat")
    chat_parser.add_argument(
        "--log-path",
        default=DEFAULT_LOG_PATH,
        help="path to the JSONL log file (default: logs/copilot.jsonl)",
    )

    triage_parser = subparsers.add_parser(
        "triage", help="triage one customer message"
    )
    triage_parser.add_argument("message", help="customer message to triage")

    rebuild_parser = subparsers.add_parser(
        "rebuild-index", help="rebuild the help center search index"
    )
    rebuild_parser.add_argument(
        "--folder",
        default="data/help",
        help="folder with the help pages (default: data/help)",
    )

    staff_parser = subparsers.add_parser("staff", help="support staff ticket desk")
    staff_sub = staff_parser.add_subparsers(dest="staff_command", required=True)

    staff_sub.add_parser("tickets", help="list open tickets")

    staff_ticket_parser = staff_sub.add_parser("ticket", help="show one ticket")
    staff_ticket_parser.add_argument("ticket_id", help="ticket number such as T-0001")

    staff_reply_parser = staff_sub.add_parser("reply", help="reply to a ticket")
    staff_reply_parser.add_argument("ticket_id", help="ticket number such as T-0001")
    staff_reply_parser.add_argument("text", nargs="+", help="reply text")

    staff_status_parser = staff_sub.add_parser("status", help="change ticket status")
    staff_status_parser.add_argument("ticket_id", help="ticket number such as T-0001")
    staff_status_parser.add_argument("status", help="new status")

    staff_approve_parser = staff_sub.add_parser(
        "approve", help="approve and pay a refund ticket"
    )
    staff_approve_parser.add_argument("ticket_id", help="refund ticket number")

    staff_reject_parser = staff_sub.add_parser(
        "reject", help="reject a refund ticket with a reason"
    )
    staff_reject_parser.add_argument("ticket_id", help="refund ticket number")
    staff_reject_parser.add_argument("reason", nargs="+", help="rejection reason")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "logs":
        run_logs(args.log_path, last=args.last)
        return 0
    if args.command == "chat":
        try:
            model = get_model()
            store = Store()
        except (RuntimeError, ValueError) as exc:
            print(f"Configuration error: {exc}")
            return 1
        run_chat(model, store, log_path=args.log_path)
        return 0
    if args.command == "triage":
        try:
            model = get_model()
        except (RuntimeError, ValueError) as exc:
            print(f"Configuration error: {exc}")
            return 1
        result = triage_message(args.message, model)
        print(result.model_dump_json(indent=2))
        return 0
    if args.command == "rebuild-index":
        return run_rebuild_index(folder=args.folder)
    if args.command == "staff":
        command = args.staff_command
        if command == "tickets":
            return run_staff_tickets()
        if command == "ticket":
            return run_staff_ticket(args.ticket_id)
        if command == "reply":
            return run_staff_reply(args.ticket_id, " ".join(args.text))
        if command == "status":
            return run_staff_status(args.ticket_id, args.status)
        if command == "approve":
            return run_staff_approve(args.ticket_id)
        if command == "reject":
            return run_staff_reject(args.ticket_id, " ".join(args.reason))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
