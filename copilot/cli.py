from __future__ import annotations

import argparse
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from copilot import config as config_module
from copilot.agent import build_agent
from copilot.logs import (
    format_event,
    format_summary,
    read_log_events,
    safe_log_event,
    summarize_logs,
)
from copilot.store import Store

DEFAULT_LOG_PATH = "logs/copilot.jsonl"
NO_LOG_MESSAGE = "No log file found yet."
CHAT_BANNER = (
    "QuickBasket staff chat. You are support staff: enter the customer's question or "
    "context, and the copilot prepares a reply for you. The copilot does not message "
    "customers directly."
)
CHAT_HELP = "Type 'new' for a new chat, 'exit' to stop."


def new_thread_id() -> str:
    """Return a unique, non-empty chat thread ID."""
    return uuid.uuid4().hex


def get_model() -> Any:
    """Load the configured chat model (kept as a CLI-level seam for tests)."""
    return config_module.get_model()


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


def _stream_reply(
    agent: Any,
    message: str,
    thread_id: str,
    log_path: str | Path,
    output_fn: Callable[[str], Any],
) -> None:
    final_reply: str | None = None
    try:
        chunks = agent.stream(
            {"messages": [{"role": "user", "content": message}]},
            config={"configurable": {"thread_id": thread_id}},
            stream_mode="updates",
        )
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            for node, update in chunk.items():
                if node != "model" or not isinstance(update, dict):
                    continue
                for item in update.get("messages") or []:
                    if getattr(item, "type", None) != "ai":
                        continue
                    tool_calls = getattr(item, "tool_calls", None) or []
                    if tool_calls:
                        for call in tool_calls:
                            name = (
                                call.get("name")
                                if isinstance(call, dict)
                                else getattr(call, "name", None)
                            )
                            if name:
                                output_fn(f"  [tool] {name}")
                    else:
                        final_reply = _content_text(item)
    except Exception as exc:
        safe_log_event(
            log_path,
            "error",
            thread_id=thread_id,
            where="chat",
            error=f"{type(exc).__name__}: chat run failed",
        )
        output_fn("Copilot: Sorry, something went wrong. Please try again.")
        return

    output_fn(f"Copilot: {final_reply or ''}")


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
        _stream_reply(agent, text, thread_id, log_path, output_fn)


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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
