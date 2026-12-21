from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from copilot.logs import format_event, format_summary, read_log_events, summarize_logs

DEFAULT_LOG_PATH = "logs/copilot.jsonl"
NO_LOG_MESSAGE = "No log file found yet."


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
        parser.error("chat is not available yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
