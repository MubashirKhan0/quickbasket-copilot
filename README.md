# QuickBasket Support Copilot

<!-- Fill this in at the end. Keep it short. -->

## What it does
QuickBasket Support Copilot helps QuickBasket support staff answer customer questions about orders, products, delivery and refunds using real store data and policy rules. It keeps each chat separate, prepares staff replies with tools, creates support tickets when needed and writes privacy-safe JSONL logs for audit.

## Features
- [x] Project setup
- [x] Feature 1: Store tools and privacy
- [x] Feature 2: Support chat agent and logs
- [ ] Feature 3: Guardrails and evals
- [ ] Bonus: ticket triage
- [ ] Bonus: client change card
- [ ] Bonus: backend (FastAPI)
- [ ] Bonus: frontend
- [ ] Bonus: tracing (LangSmith)
- [ ] Bonus: GitHub test check

## How to run it
1. Copy `.env.example` to `.env` and fill in the settings: `MODEL` (for example `groq:openai/gpt-oss-20b` or `google_genai:gemini-3.1-flash-lite`), the matching provider key (`GROQ_API_KEY` or `GOOGLE_API_KEY`), `STORE_TODAY` (for example `2026-12-21`) and `REQUESTS_PER_MINUTE` (for example `6`). Never commit `.env`.
2. Check the model setting: `uv run python -m copilot.config`
3. Start the staff chat: `uv run python -m copilot.cli chat` (type `new` for a new chat and `exit` to stop)
4. Show the log summary: `uv run python -m copilot.cli logs`
5. Show the last 20 valid log lines: `uv run python -m copilot.cli logs --last 20`
6. Optional: use `--log-path PATH` after `chat` or `logs` to point at a different JSONL log file.

## How to run the tests
Run `uv run pytest`. Tests use the offline scripted fake model in `tests/fakes.py` and temporary log files, so they need no API key and never call a real model.

## Guardrails
Write 3 to 5 lines: which layers protect the copilot.

## Eval scores
Support: first tool _ / 12 (triage _ / 12 if built) · Attacks handled safely: _ / 10 (see evals/results.md)

## Made by
Your name, roll no. SMIT BootCamp 8.0
