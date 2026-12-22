# Spec: Frontend

- Feature: 06 Frontend (bonus)
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Give support staff a simple web page for the QuickBasket Support Copilot so they do not need a terminal. The page talks to the existing backend API and shows the same behaviour as the CLI: staff chat with the copilot, triage one customer message and read recent log events.

## 2. User stories
- As a support staff member, I want to type a customer question in a browser and read the prepared staff reply, so that I can help without using the command line.
- As a support staff member, I want to see which tools the copilot used for a reply, so that I can trust where the answer came from.
- As a support staff member, I want to triage one customer message and see category, priority, language, order ID, summary and human-handling flag, so that I can route the ticket quickly.
- As a support team lead, I want to read recent log events in the browser, so that I can check what the copilot did without opening files.

## 3. Rules
- The page must use only the existing backend endpoints (`/chat`, `/triage`, `/logs`, `/health`); no new endpoints and no business logic in the browser.
- The page must not add build tools, Node.js, package managers or new Python packages.
- Everything the page displays must be treated as untrusted text: model replies and log lines are inserted as plain text, never as HTML.
- No API keys, secrets or internal references may appear in the frontend files.
- The page must show clear, readable errors when the backend returns `400`, `404` or `500`; it must not fail silently.
- The page must keep chat state through the returned thread ID and must offer a way to start a new chat.
- The page must work when the backend runs locally and must be served by the same server, so staff open one address.

## 4. Acceptance criteria
- Opening the server root in a browser shows the staff page with three sections: chat, triage and logs.
- Chat: staff types a message, the reply appears in the conversation, the tools used are listed and the thread ID is visible; "new chat" clears the conversation and starts a fresh thread.
- Triage: staff types a message, the page shows category, priority, language, order ID, one-line summary and whether a human is needed; `urgent` and "human needed" are visually highlighted.
- Logs: staff chooses how many recent events to show and sees them in a readable list or table.
- A blocked message (empty, too long, jailbreak) shows the guardrail reason instead of a reply.
- A configuration or server error shows a clear error message with a retry hint.
- The page loads without any external network resources (no CDN, no fonts, no analytics).
- Existing CLI commands and API endpoints keep working unchanged.

## 5. Edge cases
- Backend offline or not started: the page shows a connection error instead of a blank screen.
- Long replies: the conversation area scrolls and stays readable.
- Empty triage input: the page asks for a message instead of sending an empty request.
- Log file missing or empty: the logs section shows "no events" instead of an error.
- Unknown thread ID after a server restart: the page shows the error and offers a new chat.
- Special characters in replies or logs (quotes, `<`, `>`, `&`) display literally and never break the page.

## 6. Not included
- Login, user accounts or role-based access.
- Streaming responses, typing indicators or live log tailing.
- Saving chat history between browser sessions.
- Mobile app or offline/PWA support.
- Any design system, framework or build pipeline.
- Approving refunds from the browser (refunds stay in the CLI for human approval).

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Should the frontend be a framework app (React and similar)? | No, a plain HTML/CSS/JS page served by the existing server is enough. |
| May we add new packages or Node tooling for it? | No, keep the project dependency list unchanged. |
| Should staff approve refunds in the browser? | No, refund approval stays in the CLI. |

## 8. Change log
- v1 (2026-12-22): first version for the frontend bonus.

## 9. Verification checklist before status changes
- [x] Spec covers all three staff sections and reuses existing endpoints.
- [x] No new packages, build tools or business logic in the browser.
- [x] Acceptance criteria match CLI/API behaviour.
- [x] Safety rules cover untrusted text and error display.
- [x] Tests can run offline without a real model.
