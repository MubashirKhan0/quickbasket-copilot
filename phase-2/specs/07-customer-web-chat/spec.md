# Spec: Customer web chat

- Feature: 07 Customer web chat (Phase 2)
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers need a simple, phone-friendly web page to talk to the QuickBasket Customer Assistant. They log in with their customer ID and the last 4 digits of their phone, chat with the assistant, see the help center sources under each answer, see ticket numbers and status when a ticket is created, open their own tickets, ask for a person with one button, start a new chat and log out. The page only talks to our own backend and never contains API keys, secrets or other customers' data. The existing Phase 1 staff page stays unchanged.

## 2. User stories
- As a customer, I want to log in with my customer ID and the last 4 digits of my phone, so that only my orders and tickets are shown.
- As a customer, I want to chat with the assistant and see a "typing…" note while it is working, so that I know my message is being handled.
- As a customer, I want to see the help center sources under each answer, so that I can trust where the answer came from.
- As a customer, I want to see the ticket number and status in the chat when a ticket is created, so that I can follow up.
- As a customer, I want a "My tickets" view with my ticket details and staff replies, so that I can check updates without waiting.
- As a customer, I want a "Talk to a person" button, so that I can hand my chat to the QuickBasket team.
- As a customer, I want "New chat" and "Log out" controls, so that I can start fresh or end my session safely.
- As the store owner, I want the page to work on a phone-sized screen and load no external scripts or secrets, so that it is safe and easy to use.

## 3. Rules
- W1: The login screen asks for customer ID and the last 4 digits of the phone. A successful login shows the chat screen with the customer's name. A failed or locked login shows the backend's clear error message and stays on the login screen.
- W2: The chat screen shows the conversation, a message box and a Send button. While the assistant is working, the Send button is disabled and a "typing…" note is visible. Empty messages are not sent.
- W3: Under each assistant answer, the sources returned by the backend are shown. If there are no sources, no source line is shown.
- W4: When the backend returns a ticket for a message, the chat shows its ticket number and status.
- W5: A "My tickets" view lists only the logged-in customer's tickets from the backend with ticket number, status, summary, order ID when present and staff reply when present (otherwise a clear "no reply yet" message). It shows an empty message when there are no tickets and a clear error if loading fails.
- W6: A "Talk to a person" button sends a handover request through the normal chat endpoint with a clear request for a person, so the backend creates or reuses a ticket with reason `asked_for_human`, and the chat shows the reply and ticket details.
- W7: "New chat" starts a fresh conversation with a new chat ID while keeping the customer logged in. "Log out" calls the logout endpoint and forgets the token and chat state, returning to the login screen. A `401` from a protected request returns the customer to the login screen with a clear session message.
- W8: The page has no API keys, secrets or external resources. It only uses the existing backend endpoints. It uses safe text rendering, has a mobile viewport and works on a phone-sized screen. The Phase 1 staff page at `/` is unchanged.
- Error handling: Login failures, rate limits, session expiry and server errors show the backend's safe message in the page. The page never crashes or shows raw technical errors.

## 4. Acceptance criteria
- W1-a: Given the customer page, when it loads before login, then the customer ID and last 4 digits fields, login button and error area are present, and the chat screen is hidden; the error area stays empty until login fails.
- W1-b: Given valid customer ID and last 4 digits, when login is submitted, then the login endpoint is called with `customer_id` and `last4`, the token is kept in page memory, and the chat screen opens with the customer name.
- W1-c: Given wrong customer ID or digits, when login is submitted, then the backend error message is shown and the chat screen stays hidden.
- W2-a: Given the chat screen, when the customer sends a non-empty message, then the chat endpoint is called with `chat_id` and `message`, the user message appears, the Send button is disabled and the typing note is visible until the reply arrives.
- W2-b: Given an empty or whitespace-only message, when Send is pressed, then no chat request is sent.
- W3-a: Given an assistant reply with sources, then each source is shown under that assistant message; when sources are empty, no source list is shown.
- W4-a: Given an assistant reply with a ticket, then the chat shows the ticket number and status.
- W5-a: Given the customer opens "My tickets", then the tickets endpoint is called with the bearer token and each returned ticket shows its number, status, summary, optional order ID and staff reply or "no reply yet".
- W5-b: Given no tickets, then a friendly empty message is shown; given a loading error, then a clear error is shown.
- W6-a: Given the customer presses "Talk to a person", then a chat message asks for a person through the normal chat endpoint and the resulting ticket and reply are shown.
- W7-a: Given "New chat" is pressed, then the visible messages are cleared and the next request uses a new chat ID while the login token stays active.
- W7-b: Given "Log out" is pressed, then the logout endpoint is called, local token and chat state are cleared, and the login screen is shown.
- W7-c: Given a protected request returns `401`, then local session state is cleared and the login screen is shown with a session message.
- W8-a: Given the customer page assets, then they contain no secrets, API keys, external URLs, CDNs, imports or unsafe HTML injection APIs.
- W8-b: Given the page HTML and CSS, then a viewport meta tag and phone-friendly responsive rules are present.
- W8-c: Given the backend app, then the customer page is served under `/web/`, its assets load from the same path, and the Phase 1 staff page at `/` still serves the staff UI.
- W8-d: Given the page script, then every API path it calls exists in the backend.

## 5. Edge cases
- Customer presses Send twice quickly or clicks "Talk to a person" while a reply is pending: controls are disabled, only one request runs at a time.
- Empty or very long input: empty is blocked in the page; long messages stay readable and wrap without breaking the layout.
- Login response missing name: show a friendly fallback heading without crashing.
- Chat reply with empty text: still keep the conversation stable and show a safe blank assistant bubble or fallback.
- Tickets request fails or returns non-list data: show a clear error and keep the page usable.
- Logout request fails due to network or already-expired session: still clear local state and return to login.
- Chat request fails: show the error in the chat error area, keep previous messages, re-enable controls.
- Rapid view switching: navigation buttons remain usable between chat and My tickets.
- Phone-sized screens: header buttons wrap, long messages and ticket text wrap without horizontal scrolling.

## 6. Not included
- Real-time streaming replies (bonus later).
- Staff web dashboard changes; staff desk remains terminal-based.
- New backend endpoints or backend business-rule changes.
- New packages, frameworks or external CDNs/fonts.
- Saved browser login across refreshes or devices.
- File uploads, images, voice, email or SMS.
- Rebuilding the Phase 1 staff page at `/`.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Which web technology? | Plain HTML, CSS and JavaScript in the `web/` folder; no new packages or framework. |
| Where is the customer page served? | By the existing backend at `/web/`; the Phase 1 staff page stays at `/`. |
| How does "Talk to a person" work? | It sends the normal chat message `I want to talk to a person`, so the existing handover logic creates or reuses the `asked_for_human` ticket. No new endpoint. |
| How long is the login kept? | In page memory only; refreshing or logging out forgets the session. |

## 8. Change log
- v1 (2026-12-26): first version covering W1-W8, mobile safety, no-secret rules and backend serving under `/web/`.
