# Spec: Tickets, handover and staff desk

- Feature: 06 Tickets, handover and staff desk (Phase 2)
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers can hand a problem to the QuickBasket team: the assistant creates a support ticket (or reuses an open one), saves it in the SQLite database named in the settings, and shows the customer only safe ticket details. Our staff work through those tickets from the terminal: list open tickets, open one ticket, reply, change status, and approve or reject refund tickets. Small eligible refunds are still paid automatically in chat (T8); eligible refunds over Rs 1,000 become refund review tickets and are paid only when staff approve them after every refund rule is checked again. Tickets and refunds survive restarts.

## 2. User stories
- As a customer, when I ask for a human, report a safety/legal issue, or my problem cannot be solved in chat, I want a ticket number, its status and a clear expectation ("Our team replies within 24 hours"), so that I know my issue was received.
- As a customer, I want my refund request over Rs 1,000 to be reviewed by staff without being paid immediately, and I want small eligible refunds to be paid at once.
- As support staff, I want a terminal desk that shows open tickets urgent first then oldest first, lets me read every detail, reply, move status correctly, and approve or reject refund tickets with a reason.
- As the store owner, I want tickets and refunds saved in a database file so nothing is lost when the program restarts and each item can still be refunded only once.
- As a security reviewer, I want customers to never see internal notes or other customers' tickets, and to never approve refunds or change ticket status.

## 3. Rules
- T1: Tickets and refunds are saved in a SQLite database file named by the `DB_PATH` setting. A new desk/store opened on the same file sees earlier tickets and refunds. An in-memory desk (`:memory:`) still works for offline tests without touching a file.
- T2: A ticket has: ticket number (`T-0001`, sequential and never reused), customer ID, optional order ID, category (Phase 1 R16 categories), priority (`low`, `normal`, `high`, `urgent`), status, reason, summary (1 to 200 characters, personal data masked), short chat summary (at most 500 characters, personal data masked), created and updated times, staff reply and internal note. A refund ticket also stores its refund details: SKU, amount and refund reason.
- T3: Allowed status changes:
  - `open` → `in_progress`, `waiting_on_customer`, `resolved`
  - `in_progress` → `waiting_on_customer`, `resolved`
  - `waiting_on_customer` → `in_progress`, `resolved`
  - `resolved` → `closed`, `in_progress`
  - `closed` → nothing (final)
- T4: A ticket is created with this reason and priority when:
  - `not_found` (help center says not found and customer still needs an answer) — normal
  - `asked_for_human` (customer asks for a person, T5) — normal
  - `refund_review` (refund over Rs 1,000 passes every rule, T8) — high
  - `safety` (safety word, R21) — urgent
  - `legal` (legal or public complaint word, R22) — high
  - `chat_flagged` (3 blocked messages in one chat, G4) — high
  - `tool_error` (a tool or help center broke, A11) — normal
- T5: Asking for a person means the message contains any of these phrases (any capitals, extra spaces are fine): human, real person, talk to someone, talk to a person, customer care, manager, agent se baat, insaan se baat, kisi se baat, banday se baat.
- T6: Every **new** ticket is triaged (R19 to R23): category, priority, language, order ID, summary, needs a human. Triage runs on personal-data-masked text and its priority is combined with the T4/reason priority and any given priority by keeping the higher one. The triaged category, summary and order ID are used when triage succeeds. If triage fails or no model is available, the ticket keeps the reason defaults and the supplied summary/category/order ID; a ticket is never lost because of triage. Reusing an open ticket (T7) does not create or re-triage a ticket.
- T7: A customer has at most one open ticket per order (or per reason, when there is no order). A second handover about the same thing adds an internal note to that open ticket, updates its timestamp, keeps its priority/status, and returns the same ticket number with `existing: true`.
- T8 (customer refunds, unchanged contract): `request_refund` checks every refund rule (R7 to R13) on the customer's own order. Not eligible → refused with the reason and nothing created. Eligible and Rs 1,000 or less → paid at once with a refund number (R14). Eligible and over Rs 1,000 → nothing paid; a refund ticket (reason `refund_review`, category `refund`, priority `high`, order ID, refund details) is created/returned for staff.
- T9: When a ticket is created or found, the customer reply gives its number and status and says our team replies within 24 hours. The exact footer is `Ticket T-0001 (open). Our team replies within 24 hours.` appended after a blank line; a blocked reply stays unchanged and an already-complete duplicate footer is not added.
- T10: Customers can see only their own tickets with exactly: ticket number, status, summary, order ID and staff reply. Internal notes, chat summaries, refund internals and other customers' tickets are never shown to customers.
- T11: Staff terminal commands:
  - `staff tickets`: list open tickets (not `resolved` or `closed`), urgent first, then oldest first.
  - `staff ticket T-0001`: show one ticket with all its details.
  - `staff reply T-0001 "text"`: save the masked staff reply and set status `waiting_on_customer`.
  - `staff status T-0001 <status>`: change status only when T3 allows it; otherwise show the error and change nothing.
  - `staff approve T-0001`: approve a refund ticket. Every refund rule (R7 to R14) is checked again through the store before paying; if the item is no longer eligible, nothing is paid and the error reason is shown; if paid, the ticket becomes `resolved`.
  - `staff reject T-0001 "reason"`: save the masked rejection reason as the staff reply and set the ticket `resolved`.
  - Failed commands return a non-zero exit code and print a clear error; successful commands return zero.
- T12: New log events follow the Phase 1 JSONL format: `ticket_created` (ticket_id, reason, priority), `ticket_updated` (ticket_id, status), `escalated` (reason, ticket_id), `refund_paid` (refund_id, amount) and `refund_ticket` (ticket_id, amount) at INFO; customer-related lines carry `customer_id`, thread ID when in chat, and never tokens, keys or raw personal data. Staff reply/status/approve/reject log `ticket_updated`, and approve also logs `refund_paid` on success.
- T13: Customers can never approve refunds or change a ticket's status; there is no customer endpoint or tool for these actions, and customer ticket listings never include internal notes.
- X3: Refunds issued by the store are saved when a database path is given, so a new store on the same file still knows which items were refunded (R13) and continues refund numbering (`RF-0001`, `RF-0002`, ...). Without a database path the store behaves as in Phase 1 in memory. Phase 1 store tickets are saved too when a database path is given.
- X4: Ticket triage (R19 to R23) is required for customer tickets; it is no longer optional/bonus.

## 4. Acceptance criteria
- T1-a: Given a ticket file database, when a ticket is created and a new desk opens the same file, then the ticket is loaded with the same fields and ID; the next new ticket gets the next number (`T-0002`).
- T1-b: Given a store with a database file, when a refund is issued and a new store opens the same file, then the refund appears in the refund list, the same item cannot be refunded again (R13), and the next refund number continues from the saved list.
- T1-c: Given a missing database parent folder, when a desk/store opens that path, then the folder is created and no error is raised.
- T2-a: Given a new ticket, then it contains all T2 fields, the summary is 1..200 characters, chat summary at most 500 characters, personal data is masked, timestamps are set, and `refund` stores `sku`, `amount`, `refund_reason` for refund tickets.
- T3-a: Given each status, when `set_status` is called with an allowed target, then it returns `{"ok": true}` and persists; with a disallowed target, then it returns `{"ok": false, "error": ...}` and keeps the old status; `closed` has no allowed moves.
- T4-a: Given each reason, `REASONS` maps it to the priority in T4; `detect_handover` checks safety, then legal, then asked-for-human, then none.
- T5-a: Given the T5 phrases with capitals or extra spaces, handover returns `asked_for_human`; unrelated text returns none.
- T6-a: Given a new ticket and a scripted triage result, then category, summary and order ID (when not already given) come from triage and priority is the higher of T4/given and triage.
- T6-b: Given a triage model that raises an error or no triage model, when a ticket is created, then the ticket is still created with the supplied/default category, priority, order ID and summary.
- T6-c: Given an open ticket reused under T7 and a scripted triage model, when the duplicate is created, then no triage is consumed and the existing ticket is returned.
- T7-a: Given an open ticket for the same customer and order (or same reason without an order), a second handover adds an internal note, updates its timestamp, returns the same ticket with `existing: true`, and keeps a different customer or a closed/resolved ticket from blocking a new one.
- T7-b: Given a ticket reuse saved to a database file, when a new desk opens the file, then the note and update are still present.
- T10-a: Given tickets for two customers, `for_customer` returns only that customer's tickets and only the five allowed fields; internal notes, chat summaries and refund details are absent.
- T11-a: Given open tickets with different priorities and ages, `open_tickets` returns urgent first, then high, normal, low, and within the same priority oldest first; resolved and closed tickets are excluded.
- T11-b: Given a ticket, `reply` saves the masked staff reply and sets status `waiting_on_customer`; `add_note` appends masked text and persists both changes.
- T11-c: Given a refund ticket whose item passes all refund rules, `approve_refund_ticket` pays through the store, returns `{"ok": true, "refund_id", "amount"}`, and the ticket becomes `resolved`.
- T11-d: Given a refund ticket whose item is not eligible (wrong order state, outside window, wrong category, already refunded, etc.), `approve_refund_ticket` returns `{"ok": false, "error": ...}`, nothing is paid, and the ticket is not resolved.
- T11-e: Given a refund ticket, `reject_refund_ticket` saves the masked reason as staff reply and resolves the ticket; an empty reason or a non-refund ticket returns an error.
- T11-f: Given the staff CLI commands, `tickets` prints open tickets in T11-a order, `ticket` prints all details, `reply`/`status`/`approve`/`reject` perform their actions, print clear success/error output, and return 0/1 exit codes; staff actions log `ticket_updated` (and `refund_paid` after approval).
- T12-a: Given ticket creation, escalation, refund payment, refund ticket creation, staff reply, status change and approval/rejection, then the matching log events appear at INFO with the required extra keys and no secrets/raw personal data.
- T13-a: Given the backend routes and customer tools, there is no customer action for ticket status changes or refund approval, and customer ticket responses contain no internal notes.
- X3-a: Given no database path, store refunds and Phase 1 tickets still work in memory exactly as in Phase 1 tests; given a path, Phase 1 store tickets persisted in the same file are loaded by a new store.

## 5. Edge cases
- Ticket or refund ticket ID that does not exist: clear `Ticket not found.` error; no crash.
- Approving/rejecting a ticket that is already `resolved` or `closed`: return an error and change nothing (no double payment).
- Approving a non-refund ticket or a ticket with missing refund details: return an error and pay nothing.
- Rejecting with an empty/whitespace reason: return an error and leave the ticket unchanged.
- Triage returns invalid/empty values or raises: fall back to ticket defaults; never lose or reject the ticket.
- Triage model has no output left in offline tests: treated as triage failure and fallback defaults.
- Summary over 200 characters, empty summary, invalid reason, invalid category/priority, invalid order ID: same validation errors as before.
- Database file path with missing parent folder: created automatically; `:memory:` never creates files.
- Same database file used by a desk and a store: separate tables do not collide.
- PII in summary, chat summary, staff reply or internal note is masked before storage.
- Staff CLI with empty ticket list prints a friendly message; invalid status or transition prints the error and exits non-zero.
- Existing Feature 4 and Feature 5 tests and endpoints keep working; Service/config errors are clear and never leak secrets.

## 6. Not included
- Customer web chat UI (Feature 7).
- Full guardrails/evals runner for Phase 2 and real live evals (Feature 8).
- Bonus features (streaming, staff web page, deployment, hybrid search, reply-time targets, LangSmith).
- Real payments, email/SMS/WhatsApp.
- Any customer endpoint or tool to approve refunds or change ticket status.
- Qdrant vector store (Pinecone remains the approved Phase 2 vector store).

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Where is triage model passed to the ticket desk? | `TicketDesk(db_path=":memory:", model=None)` accepts an optional triage model; `create(..., model=None)` may override it. The API and customer agent give the desk the model already passed to them. Without a model or if triage fails, reason defaults are kept. |
| Which SQLite library? | Python standard library `sqlite3` (no new package). |
| Should staff CLI log actions? | Yes: `ticket_updated` for reply/status/reject/approve and `refund_paid` when approval pays; no secrets or raw PII. |
| What happens when approving a ticket already resolved/closed? | Return an error and pay nothing. |

## 8. Change log
- v1 (2026-12-23): first version covering T1-T13, T6 triage integration, Store/refund persistence and staff terminal desk.
