# Plan: Customer web chat

- Spec: `phase-2/specs/07-customer-web-chat/spec.md`
- Feature: 07 (Phase 2), after Feature 6 (`abd9eaf`).

## 1. What exists before this feature
- Backend endpoints for customers are already complete:
  - `POST /api/login` accepts `{"customer_id", "last4"}` and returns `{"token", "customer_id", "name"}` (401 wrong, 429 locked).
  - `POST /api/logout` with `Authorization: Bearer <token>` returns `{"ok": true}` and clears the token.
  - `POST /api/chat` with header and `{"chat_id", "message"}` returns `{"chat_id", "reply", "sources", "ticket"}`. Ticket is `{"ticket_id", "status"}` or `None`.
  - `GET /api/tickets` with header returns `{"tickets": [...]}` with only `ticket_id`, `status`, `summary`, `order_id`, `staff_reply`.
- Handover in `/api/chat` creates or reuses an `asked_for_human` ticket for safety, legal or person-request messages.
- `copilot/api.py` currently mounts the Phase 1 staff UI from `copilot/static` at `/` using `StaticFiles(..., html=True)`.
- There is no `web/` folder and no customer web page yet.

## 2. Design decisions
- **Plain static site** in repo-root `web/`:
  - `web/index.html`: semantic single-page app with login view and app view (chat panel + My tickets panel), all controls and accessible labels.
  - `web/styles.css`: mobile-first responsive styling, no external fonts/images/imports, `[hidden] { display: none !important; }`, touch-friendly buttons, wrapping messages.
  - `web/app.js`: small IIFE with in-memory state `{token, customerId, name, chatId, messages, busy}`, safe DOM rendering only (`createElement`, `textContent`, `replaceChildren`), API helper for JSON + bearer token, UI helpers. No localStorage/sessionStorage, no `innerHTML`, no external URLs.
- **Serving** in `copilot/api.py`:
  - Add `WEB_DIR = Path(__file__).resolve().parent.parent / "web"`.
  - Before the existing `/` static mount, add `app.mount("/web", StaticFiles(directory=WEB_DIR, html=True), name="customer-web")`.
  - Existing API routes are declared before the mounts, so `/api/*` keeps working; `/` still serves the Phase 1 staff frontend; unknown paths still 404.
- **Page flow**:
  - Login form validates non-empty fields, disables the submit button while requesting, calls `POST /api/login`; error details are shown in `login-error`.
  - On success keep token only in memory, store customer id/name, generate a fresh chat id, show app view and focus chat input.
  - Chat submit trims text, ignores empty, appends user bubble, disables Send/input/Talk/New chat/My tickets while requesting, shows `typing-indicator`, calls `POST /api/chat`, appends assistant bubble with reply, sources list and optional ticket line. Errors go to `chat-error`; `401` clears session and returns to login with a session message.
  - "Talk to a person" uses the same send flow with the fixed message `I want to talk to a person`.
  - "New chat" makes a fresh unique `chat_id`, clears messages and errors, stays logged in.
  - "My tickets" shows tickets panel, calls `GET /api/tickets`; displays ticket cards (number, status, summary, optional order id, staff reply or "No reply yet."), empty state and error state; Back to chat returns to chat without losing conversation.
  - "Log out" calls `POST /api/logout`, ignores network/401 errors, always clears token/chat/messages and returns to login.
- **Safe DOM / no secrets**: JS builds nodes with `document.createElement` and `textContent`; all endpoint strings are existing same-origin paths; no API keys, model names, internal reference markers, external URLs or CDN references.

## 3. Files and functions
| File | Change |
|---|---|
| `web/index.html` | New customer page: login form, chat panel, My tickets panel, accessibility labels, viewport meta. |
| `web/styles.css` | New mobile-friendly styling for views, messages, sources, tickets, typing note, errors and buttons. |
| `web/app.js` | New customer page logic for login, chat, typing indicator, sources, ticket display, talk-to-person, my tickets, new chat, logout and session-expiry handling. |
| `copilot/api.py` | Add `WEB_DIR` and mount customer page at `/web` before the existing `/` mount; no API behavior changes. |
| `tests/test_web.py` | New offline tests for serving assets, Phase 1 root unchanged, required controls/text, endpoints called exist, no unsafe DOM APIs, no secrets/external resources, mobile viewport/CSS, and no forbidden dependencies/state leaks. |
| `phase-2/specs/07-customer-web-chat/*` | Spec/plan/tasks only in the docs step. |

## 4. Test plan (offline, no browser or network; `TestClient(create_app())` + static asset checks)
`tests/test_web.py`:
1. `test_W8_customer_page_served_at_web_and_staff_page_stays_at_root` — `/web/` returns 200 html with login screen; `/` still contains Phase 1 staff controls; `/web/app.js` and `/web/styles.css` served with correct content types; `/web/missing.txt` 404.
2. `test_W1_W2_W5_W6_W7_page_has_required_controls_and_text` — required IDs and labels: login fields/form/error, chat messages/form/input/send, typing indicator, talk-to-person, new chat, my tickets, logout, tickets view/list, back to chat; W6 fixed phrase present.
3. `test_W3_W4_W5_script_renders_sources_tickets_and_ticket_fields` — JS handles `sources`, `ticket`, `ticket_id`, `status`, `summary`, `order_id`, `staff_reply`, `No reply yet`.
4. `test_W2_W6_W7_script_uses_existing_api_endpoints_and_auth` — JS references `/api/login`, `/api/logout`, `/api/chat`, `/api/tickets`, uses `Authorization`/`Bearer`, request fields `customer_id`, `last4`, `chat_id`, `message`, `state` token, disabled button and typing visibility.
5. `test_W8_web_assets_have_no_secrets_external_resources_or_unsafe_dom` — no `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`document.write`, no `localStorage`/`sessionStorage`, no secrets/leak markers, no `http://`/`https://`/`//cdn`/`@import`/`url(`, no `<script src="http`.
6. `test_W8_mobile_viewport_and_responsive_css` — viewport meta present; CSS has media query, max-width/width 100% rules, wrapping rules and `hidden` rule.
7. `test_W8_page_assets_link_only_local_files` — index uses relative `styles.css` and `app.js` only, no external links.

Manual smoke (optional, needs backend running): open `http://localhost:8000/web/`, log in as C-101 / 4567, send a question, open My tickets, press Talk to a person, New chat and Log out.

## 5. Commands
- `uv run pytest tests/test_web.py -q` (feature tests)
- `uv run pytest -q` (full suite)
- `uv run uvicorn copilot.api:create_app --factory --reload` (manual smoke at `/web/`)

## 6. Risks / guardrails
- Do not change backend endpoints, auth, guardrails or Phase 1 staff UI behavior; existing 266 tests must stay green.
- Never expose tokens/secrets in HTML/JS/logs; token lives only in page memory.
- Never use unsafe HTML injection for backend text, topics, sources, ticket summaries or staff replies.
- No new packages; plain HTML/CSS/JS only.
- `.env`, `logs/`, `db/` remain untouched/uncommitted.
