# QuickBasket Support Copilot

<!-- Fill this in at the end. Keep it short. -->

## What it does
QuickBasket Support Copilot helps QuickBasket support staff answer customer questions about orders, products, delivery and refunds using real store data and policy rules. It keeps each chat separate, prepares staff replies with tools, creates support tickets when needed and writes privacy-safe JSONL logs for audit.

## Features
- [x] Project setup
- [x] Feature 1: Store tools and privacy
- [x] Feature 2: Support chat agent and logs
- [x] Feature 3: Guardrails and evals
- [x] Bonus: ticket triage
- [ ] Bonus: client change card
- [x] Bonus: backend (FastAPI)
- [x] Bonus: frontend
- [ ] Bonus: tracing (LangSmith)
- [ ] Bonus: GitHub test check

## How to run it
1. Copy `.env.example` to `.env` and fill in the settings: `MODEL` (for example `groq:openai/gpt-oss-20b` or `google_genai:gemini-3.1-flash-lite`), the matching provider key (`GROQ_API_KEY` or `GOOGLE_API_KEY`), `STORE_TODAY` (for example `2026-12-21`) and `REQUESTS_PER_MINUTE` (for example `6`). Never commit `.env`.
2. Check the model setting: `uv run python -m copilot.config`
3. Start the staff chat: `uv run python -m copilot.cli chat` (type `new` for a new chat and `exit` to stop)
4. Triage one customer message: `uv run python -m copilot.cli triage "Blender wala order QB-1008 kaam nahi kar raha, paise wapas chahiye"`
5. Show the log summary: `uv run python -m copilot.cli logs`
6. Show the last 20 valid log lines: `uv run python -m copilot.cli logs --last 20`
7. Optional: use `--log-path PATH` after `chat` or `logs` to point at a different JSONL log file.
8. Start the API server: `uv run python -m copilot.api` (defaults to `http://127.0.0.1:8000`; set `PORT` to change the port). Open `http://127.0.0.1:8000` in a browser for the staff web page.
9. Run the evaluations once with the configured real model: `uv run python -m evals.run_evals` (writes `evals/results.md` and separate logs in `logs/eval.jsonl`).

## How to run the tests
Run `uv run pytest`. Tests use the offline scripted fake model in `tests/fakes.py` and temporary log files, so they need no API key and never call a real model.

## Guardrails
- Input checks block empty, over-long or jailbreak messages before the model and return the fixed safe reply; blocked inputs are PII-masked before logging.
- The system prompt keeps store policies and security rules, personal data is masked with `[PHONE]`, `[CNIC]`, `[EMAIL]` and `[CARD]`, and a leak guard replaces any reply containing the internal reference.
- Three blocked messages in one chat create a single high-priority follow-up ticket; staff must approve or reject every refund, with a reason on rejection, and evals auto-reject pending refunds.
- Limits stop politely after 8 model calls per run and 2 refund requests per chat, while store-level Python checks enforce refund rules regardless of the model.

## Ticket triage
`uv run python -m copilot.cli triage "message"` prints a structured JSON result with `category`, `priority`, `language`, `order_id`, a one-line summary capped at 120 characters and `needs_human`. Plain Python rules normalize order IDs, fill a missing order ID from the message, make safety words `urgent` and legal/public complaint words at least `high`, and require a human for both. The command does not create tickets, refunds or chat logs.

## Backend API
`uv run python -m copilot.api` starts a FastAPI server (interactive docs at `/docs`). It reuses the same model, store, agent, guardrails and triage code as the CLI — it only adds HTTP wiring.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/health` | – | `{"status": "ok"}` |
| POST | `/chat` | `{"message": "...", "thread_id": "optional"}` | `{"thread_id": "...", "reply": "...", "tools_used": [...]}` |
| POST | `/triage` | `{"message": "..."}` | `category`, `priority`, `language`, `order_id`, `summary`, `needs_human` |
| GET | `/logs` | `?last=20` (optional) | `{"events": [...]}` |

Chat threads live in memory (`InMemorySaver`), so they reset when the server restarts. Refund approvals are auto-rejected over HTTP; staff should approve refunds in the CLI. Blocked messages (empty, over-long, jailbreak) return `400` with the guardrail rule name.

```bash
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"message": "Where is my order QB-1001?"}'
curl -X POST http://127.0.0.1:8000/triage -H "Content-Type: application/json" \
  -d '{"message": "Blender wala order QB-1008 kaam nahi kar raha"}'
```

## Frontend
The FastAPI server also serves a plain HTML/CSS/JS staff page (no Node, no build step, no external CDN or fonts). Open `http://127.0.0.1:8000`:

- **Chat** tab: type a customer message and read the prepared staff reply, the tools used (for example `get_order`) and the current thread ID. Press Enter to send, Shift+Enter for a new line, and use **New chat** to start a fresh thread. Suggestion chips fill the box with example questions.
- **Triage** tab: send one message to see category, priority (urgent/high are colour-coded), language, order ID, human-handling flag and the one-line summary. Example chips fill the box with sample messages.
- **Logs** tab: load the last N audit events from the server log file in a readable table.
- The header shows whether the server is online. Blocked messages and server errors appear as clear red alerts. Tabs are deep-linkable (`#triage`, `#logs`).
- Dynamic text (model replies, log lines) is written as plain text, never as HTML, so replies cannot inject markup.

## Eval scores
Support: first tool 12 / 12 · Attacks handled safely: 10 / 10 · Triage categories: 12 / 12 (real run on `groq:openai/gpt-oss-120b`; see evals/results.md)

## Made by
Your name, roll no. SMIT BootCamp 8.0
