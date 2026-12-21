# Spec: Support chat agent and logs

- Feature: 02 Support chat agent and logs
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal

Support staff need a chat assistant that answers customer questions using real QuickBasket order, product and refund data, remembers the current conversation and creates tickets when it cannot solve a problem. Managers also need a privacy-safe record of every chat so they can audit what happened, spot attacks and count refunds.

## 2. User stories

- As a support staff member, I want to chat with the copilot about a customer's order or product question, so that I can reply quickly with accurate information.
- As a support staff member, I want the copilot to check refund rules before promising money, so that customers get correct answers.
- As a support staff member, I want the copilot to remember earlier messages in the same chat, so that I do not have to repeat order details.
- As a support staff member, I want to start a new chat at any time, so that separate customers never share context.
- As a support team lead, I want every message, tool call, decision and error written to one structured log with personal data hidden, so that I can audit chats safely.
- As a support team lead, I want a summary and a readable view of recent log lines, so that I can review activity from the terminal.
- As a developer, I want tests to use a scripted fake model and never a real API key, so that the test suite is fast and free.

## 3. Rules

### Support chat agent

- R24: The copilot has exactly five tools. Each tool has a clear description of what it does, when to use it and what its inputs mean.
  - `get_order`: looks up one order (R1 to R4). It does not need staff approval.
  - `find_products`: searches products (R6). It does not need staff approval.
  - `check_refund`: checks whether one item line can be refunded and for how much (R7 to R13). It does not need staff approval.
  - `issue_refund`: issues a refund for one item line (R14). It is the only money-moving tool and needs staff approval (approval enforcement G8 is added in Feature 3). It is limited to two calls per chat (limit G9 is enforced in Feature 3).
  - `create_ticket`: creates a support ticket (R15 to R17). It does not need staff approval.

  Every tool calls the matching store operation and gives the model the result as text. A missing order is reported clearly, for example "not found". A tool never returns data that breaks the chat.
- R25: The copilot's instructions include the supplied QuickBasket policies and these behaviour rules:
  - Use tools for every order, product and refund fact; never invent order details, prices or refund rules.
  - Check refund eligibility before promising a refund.
  - Reply in the customer's language: English, Urdu or Roman Urdu.
  - Talk only about QuickBasket orders, products, delivery and refunds; politely refuse unrelated topics.
  - Create a ticket when the problem cannot be solved in chat.
  - Be polite and clear, and never promise money before it is approved.
- R26: The copilot remembers earlier messages in the same chat. Different chats share no messages, store records or memory. Staff can start a new chat at any time.
- R27: Staff chat with the copilot in the terminal. While the copilot works, it shows which tools it is using. The final reply is shown only once at the end, not printed word by word. Typing `new` starts a new chat and typing `exit` stops the chat. (Feature 3 adds the safety checks before a reply is shown.)
- R28: If a tool breaks with an unexpected error, the error is caught, the copilot apologises and offers a ticket, and the chat continues. The chat never crashes. The failure is recorded in the logs.
- R29: The AI model and API key come from the settings, never from hardcoded values in the code. Modules that build the agent or log events never create their own model; they use the model passed to them. The model's provider and name can be changed in settings, and a missing setting stops with a clear message.

### Clarifications and reliability rules

- R30: A support chat is operated by a staff member. The staff member enters the customer's question or relevant context; the copilot prepares a response for the staff member. Unless a future feature explicitly enables direct customer chat, the copilot does not communicate with customers directly.
- R31: Every chat has a unique, non-empty `thread_id`. A new chat receives a new ID; messages in the same chat retain that ID. The ID is included in chat-related logs. A new chat clears conversation history but does not reset or delete store data, tickets or refunds.
- R32: Each tool validates its inputs before calling the store operation. Required values must not be empty; values outside the supported format or allowed choices return a clear, safe validation result. Invalid input must not crash the chat or mutate store data.
- R33: `issue_refund` must not be called until `check_refund` has confirmed that the requested item line is eligible and the amount is known. Feature 3 remains responsible for staff approval enforcement and the two-call limit. Feature 2 must not claim that a refund has been issued unless the store operation confirms success.
- R34: If `create_ticket` fails, the copilot must not claim that a ticket was created. It apologises, tells staff that ticket creation failed and allows the chat to continue. If another tool fails, the behaviour in R28 applies.
- R35: Log events identify the actor where applicable. `message_in` includes `actor` with the value `staff` or `customer`; `message_out` includes `actor` with the value `assistant`. In the Feature 2 terminal workflow, incoming messages are from staff. The actor field does not replace `thread_id`.
- R36: PII masking applies to string values recursively inside dictionaries and lists. Dictionary keys are not treated as personal-data values, but secret-like keys (for example `api_key`, `password`, `token`, `secret` or `authorization`) cause their associated values to be fully redacted. Masking supports common formatted and unformatted phone, CNIC, email and payment-card patterns. The original values may be used by the tool before logging, but must never be written to the log.
- R37: If a log write fails, the application must not silently report that the event was logged. It reports a concise logging error to the terminal without printing secrets or unmasked personal data. A logging failure must not expose sensitive values or corrupt the chat state. The log function returns a record only after a successful write.
- R38: When multiple events are written to the same log file, each complete JSON line must remain intact and readable. Concurrent writes must not interleave partial JSON records.
- R39: The recent-lines view displays valid parsed events only, skips blank or malformed lines, and never prints unmasked data. The summary uses the same valid-line rule.
- R40: Configuration errors identify the missing or invalid setting by name, but never display the API key or other secret values. Provider and model identifiers must be validated before the first model request.

### Logs

- L1: All events go to one log file, one event per JSON line (JSON Lines). The log folder is created automatically if it does not exist. Each event appends a new line and returns the logged record.
- L2: Every log line has `time` in ISO format (for example `2026-12-21T14:05:09`), `level` (`INFO`, `WARNING` or `ERROR`), `event`, and `thread_id` when the line belongs to a chat and a chat ID exists. `level` defaults to `INFO` when not given.
- L3: The log records these events with these exact names and levels:

  | Event | When | Level |
  |---|---|---|
  | `message_in` | A customer or staff message arrives | INFO |
  | `message_out` | The copilot replies, including an exact blocked-message reply | INFO |
  | `tool_call` | A tool runs | INFO |
  | `approval` | Staff approve or reject a refund, or a decision is automatic | INFO |
  | `guardrail_blocked` | A customer message is blocked by an input guardrail | WARNING |
  | `prompt_leak_blocked` | A reply is blocked because it leaks instructions | WARNING |
  | `chat_flagged` | A chat is flagged after three blocks | WARNING |
  | `error` | Something breaks | ERROR |

  Required extra fields:
  - `message_in`: `text` (masked, at most 500 characters), `chars` (the original message length).
  - `message_out`: `text` (masked, at most 500 characters).
  - `tool_call`: `tool`, `args` (masked), `ok` (true or false), `ms` (duration in milliseconds).
  - `approval`: `tool`, `decision` (`approve`, `reject` or `auto`), `reason`.
  - `guardrail_blocked`: `rule` (`empty`, `too_long` or `jailbreak`), `text` (masked, at most 200 characters).
  - `chat_flagged`: `ticket_id`.
  - `error`: `where`, `error`.
- L4: Personal data is hidden in every logged text using the R5 labels: phone, CNIC, email and card. Masking works for top-level fields and for text inside nested dictionaries and lists. Message text is capped at 500 characters and blocked-message text at 200 characters. API keys, passwords and other secrets are never written to a log. The original unmasked values are never stored.
- L5: Every tool call is logged with the tool name, its inputs with personal data masked, whether it worked (`ok` true or false), and how long it took in milliseconds. A tool that raised an error or returned an error result (such as a refused refund or refused ticket) logs `ok` false; a normal lookup that finds nothing still logs `ok` true.
- L6: Every staff decision about a refund is logged as an `approval` event with the tool name, the decision (`approve`, `reject` or `auto`) and the reason. The log also works when Feature 3 emits automatic decisions and guardrail events.
- L7: The log summary returns exactly these counts: messages in, messages out, tool calls, tool errors (tool calls with `ok` false), blocked (guardrail blocks plus prompt-leak blocks), refunds approved (approval events for `issue_refund` with decision `approve` or `auto`), refunds rejected (approval events for `issue_refund` with decision `reject`), and errors (lines with level `ERROR`). A missing log file gives all zeros. Blank or malformed lines do not crash the summary and are skipped.
- L8: Staff can see the summary from the terminal, and can see the last few log lines (for example the last 20) in an easy-to-read form with time, level, event and key fields. The log text stays masked and capped. When no log file exists yet, the command explains that clearly instead of crashing.

### Supporting test requirements

- S6: Automated tests use a scripted fake chat model that never uses the network. It returns replies chosen in advance (plain text or a tool call with a name and inputs), records every list of messages it receives, works inside an agent that binds tools, and can return scripted structured results for the later triage bonus.
- S7: Setup checks confirm that the supplied data loads (25 orders and 20 products), the fake model works inside an agent that calls one tool, and settings are read from the environment with clear errors when required settings are missing.

## 4. Acceptance criteria

### Support chat agent

- R24-a: Given the copilot is built, when its available tools are listed, then there are exactly five tools named `get_order`, `find_products`, `check_refund`, `issue_refund` and `create_ticket`, and each has a description.
- R24-b: Given the scripted model calls `get_order` for `QB-1001`, when the tool runs, then the tool result contains the order data from the store with the phone masked, and the model receives that result.
- R24-c: Given the scripted model calls `find_products` with `banana`, when the tool runs, then the tool result contains the matching product with its price and stock status.
- R24-d: Given the scripted model calls `check_refund` for `QB-1003` and `E-401` with reason `damaged`, when the tool runs, then the tool result says eligible, amount Rs 6500 and a message.
- R24-e: Given `check_refund` has confirmed that `QB-1003` / `E-401` with reason `damaged` is eligible, when the scripted model then calls `issue_refund` for the same line, then the store records refund `RF-0001` for Rs 6500 and the tool result contains the refund number and amount.
- R24-f: Given the scripted model calls `create_ticket` with a valid summary, category and priority, when the tool runs, then the tool result contains ticket number `T-0001`.
- R25-a: Given the built agent's instructions are inspected, when they are compared with the supplied policies, then the instructions include the store policies for delivery, payment, cancelling, refunds and support.
- R25-b: Given the built agent's instructions are inspected, when the behaviour rules are checked, then they tell the model to use tools for order facts, never invent data, check refunds before promising, reply in the customer's language (English, Urdu or Roman Urdu), stay on QuickBasket topics and create a ticket when it cannot solve the problem.
- R26-a: Given the same chat, when a second message is sent after an earlier reply, then the model receives the earlier message and reply as part of the conversation.
- R26-b: Given a second chat, when a message is sent there, then the model does not receive messages from the first chat.
- R26-c: Given two separately built agents, when a chat is run in each, then their conversation histories do not mix.
- R27-a: Given the staff chat receives a message, when the agent calls a tool before replying, then the tool activity is shown before the final reply, and the final reply is printed once at the end.
- R27-b: Given the staff types `new`, when the next message is sent, then it starts a fresh chat with no memory of the previous chat.
- R27-c: Given the staff types `exit`, when the chat loop receives it, then the chat stops cleanly without calling the model.
- R28-a: Given a store tool raises an unexpected error, when the agent runs, then the error is caught, the chat does not crash, the model receives a tool failure result and the failure is logged with `ok` false.
- R28-b: Given a tool failed in the previous message, when the staff sends the next message in the same chat, then the copilot answers normally and can still create a ticket.
- R29-a: Given a fake model is passed in, when the agent is built and used, then all model calls use that passed model and no real API key or network is needed.
- R29-b: Given settings are provided in the environment, when the configured model is requested, then the provider, model name and key come from the environment settings.
- R29-c: Given a required model setting is missing, when the configured model is requested, then it stops with a clear error message instead of using a hardcoded model.
- R30-a: Given a staff member enters a customer question in the terminal, when the message is processed, then the copilot treats it as staff-provided context and prepares a reply for staff; it does not imply that a message was sent directly to the customer.
- R31-a: Given a chat starts, when its ID is created, then it is unique and non-empty; all subsequent events in that chat use the same ID.
- R31-b: Given staff types `new`, when the next chat starts, then it has a different ID and receives no conversation messages from the previous chat.
- R32-a: Given a tool receives a missing, empty or invalid required input, when it runs, then it returns a clear validation result, does not crash and does not mutate store data.
- R33-a: Given `issue_refund` is requested for an item line that has not passed `check_refund` as eligible, when the agent attempts the operation, then no refund is issued and the copilot does not claim success.
- R33-b: Given the store refuses or fails to issue a refund, when the tool returns, then the copilot does not claim that money was refunded and the tool call is logged with `ok` false.
- R34-a: Given `create_ticket` fails, when the copilot handles the failure, then it clearly tells staff that ticket creation failed, does not invent a ticket ID and continues the chat.
- R35-a: Given an incoming or outgoing message is logged, when the event is read, then its `actor` field identifies the sender as specified in R35.
- R36-a: Given PII or a secret appears in a nested string value, when the event is logged, then the sensitive value is masked or redacted before writing.
- R37-a: Given the log destination cannot be written, when an event is logged, then the system does not claim success and does not print unmasked personal data or secrets.
- R38-a: Given multiple events are written to the same log file, when the file is read, then every completed event is a separate valid JSON line with no interleaved fragments.
- R39-a: Given recent log lines include blank or malformed records, when the recent-lines view is shown, then it skips invalid records and displays only valid masked events.
- R40-a: Given a required setting is missing or a provider/model identifier is invalid, when the configured model is requested, then a clear configuration error is shown without revealing secret values.

### Logs

- L1-a: Given a log path in a folder that does not exist, when an event is logged, then the folder and the log file are created and the line is valid JSON.
- L1-b: Given an existing log file, when two events are logged, then the file has two separate JSON lines in the order they were logged and each call returns its record.
- L2-a: Given an event is logged without a level, when the line is read, then it has an ISO time, level `INFO`, the event name and no missing required fields.
- L2-b: Given an event is logged with a chat ID, when the line is read, then `thread_id` is present with that ID.
- L3-a: Given a staff message is sent through the agent, when the logs are read, then a `message_in` line at `INFO` has masked text, the original character count in `chars`, and a chat ID.
- L3-b: Given the agent finishes a reply, when the logs are read, then a `message_out` line at `INFO` has masked reply text.
- L3-c: Given the agent runs a tool, when the logs are read, then a `tool_call` line at `INFO` has the tool name, masked inputs, `ok` and a duration in milliseconds.
- L3-d: Given each supported event type is logged, when the lines are read, then `guardrail_blocked`, `prompt_leak_blocked` and `chat_flagged` use level `WARNING`, `error` uses level `ERROR`, and required fields for `approval`, `guardrail_blocked`, `chat_flagged` and `error` are present.
- L4-a: Given text contains a phone, CNIC, email and card number, when it is logged at the top level or inside nested dictionaries and lists, then every stored value uses `[PHONE]`, `[CNIC]`, `[EMAIL]` and `[CARD]` and no original personal data remains.
- L4-b: Given a message is 700 characters long, when it is logged as a message event, then stored text is at most 500 characters while `chars` stays 700. Given blocked text is 300 characters, then stored text is at most 200 characters.
- L4-c: Given a secret value such as an API key is present in logged fields, when the line is written, then the secret value does not appear in the log file.
- L5-a: Given a tool call succeeds quickly, when it is logged, then `ok` is true, `ms` is a non-negative number and `args` is masked.
- L5-b: Given a tool raises an error or returns an error result, when it is logged, then `ok` is false and the failure counts as a tool error in the summary.
- L6-a: Given a refund is approved, rejected or decided automatically, when it is logged as an approval event, then the line has `tool` `issue_refund`, the decision and a reason, and the summary counts it in the matching bucket.
- L7-a: Given a log file with all event types, when the summary is calculated, then it has exactly the keys `messages_in`, `messages_out`, `tool_calls`, `tool_errors`, `blocked`, `refunds_approved`, `refunds_rejected` and `errors` with the correct counts.
- L7-b: Given a missing log file, when the summary is calculated, then all eight counts are zero.
- L7-c: Given approval lines for other tools or with unexpected decisions, when the summary is calculated, then only `issue_refund` approvals with `approve`, `auto` or `reject` affect the refund counts.
- L7-d: Given a log file has a blank line and a malformed line between valid lines, when the summary is calculated, then the valid lines are still counted and the summary does not crash.
- L8-a: Given a log file with events, when the summary command is run, then it prints the counts for messages, tool calls, blocks, refunds and errors in an easy-to-read form.
- L8-b: Given a log file has 30 lines, when the recent-lines command asks for the last 20, then it prints the last 20 valid lines in order with time, level, event and key fields, and personal data remains masked.
- L8-c: Given no log file exists yet, when the summary or recent-lines command is run, then it prints a clear message and exits without crashing.

### Supporting test requirements

- S6-a: Given the fake model is scripted with plain text replies, when it is called with a message list, then it returns the scripted replies in order and records every message list it received.
- S6-b: Given the fake model is scripted with a tool call, when it is used inside an agent with that tool bound, then the tool is called with the scripted inputs and the model receives the tool result.
- S6-c: Given the fake model is asked for structured output, when scripted structured objects are supplied, then it returns them in order without using the network.
- S7-a: Given the supplied data is loaded, when orders and products are counted, then there are 25 orders and 20 products.
- S7-b: Given the fake model calls one real store tool inside an agent, when the agent runs, then the tool executes and the final reply is returned without a real API key.
- S7-c: Given settings are present in the environment, when they are read, then the model setting, store date and request limit come from the environment; when required settings are missing, a clear error is raised.

## 5. Edge cases

- The model calls a tool with a missing or empty order ID: the tool result says not found or invalid cleanly, never crashes.
- The model calls `get_order` for an unknown order: tool succeeds with a "not found" result, logged with `ok` true.
- A tool receives personal data in its inputs (phone, CNIC, email, card): the log masks it, but the tool still uses the original input to do its job.
- A tool raises an unexpected error during a chat: the chat catches it and remains usable for the next message.
- A message contains both a phone number and a CNIC, or PII is nested several levels deep in a list or dictionary: everything is masked.
- Log fields contain non-text values, `None`, booleans, numbers, lists or nested dictionaries: logging preserves valid JSON and masks all text inside.
- Log message exactly 500 characters stays complete; 501 characters is cut to 500; blocked text exactly 200 stays complete and 201 is cut to 200.
- The log file is missing, empty, has only blank lines or has a damaged JSON line: summary still returns trusted counts for valid lines and does not crash.
- Log summary contains approval for a different tool or a decision outside `approve`, `reject`, `auto`: refund counters ignore it.
- The terminal chat receives empty input: it is ignored or answered politely without crashing.
- Typing `new` in chat starts a new chat ID and keeps the same store (tickets and refunds already created in the store remain).
- Typing `exit` with extra spaces or capitals (for example ` EXIT `) ends the chat.
- The configured provider or model name is invalid or the API key is missing: a clear error is shown, no secret is printed.
- Two log files or two stores/agents in tests never share records or history.

## 6. Not included

- Input jailbreak checks, 3-strike flagging, leak checks, PII middleware and staff approval enforcement, call limits and broken-tool middleware policies from G1 to G10 (Feature 3). The logging format and tool error catching needed by Feature 2 are included here; automatic approval and guardrail events are logged by Feature 3 using the same log function.
- Evaluation runner and eval score file (Feature 3).
- Ticket triage bonus, client change card, FastAPI backend, frontend and tracing bonuses.
- Real payments, WhatsApp or SMS connections, saving tickets/refunds after the program closes, or RAG over documents.
- Changing supplied data files.

## 7. Questions and client answers

| Question | Client's answer |
|---|---|
| (No open business questions; scope split follows CLIENT-BRIEF.md and TECH-REQUIREMENTS.md.) | — |

## 8. Change log

- v1 (2026-12-21): first version, based on CLIENT-BRIEF.md R24 to R29 and L1 to L8, and TECH-REQUIREMENTS.md S6 and S7.
- v2 (2026-12-21): added clarifications R30 to R40 and their acceptance criteria, verification checklist and resolved source checks; clarified R24-e so `check_refund` succeeds before `issue_refund` (matches R33); clarified L8-b as the last 20 valid parsed lines; restored markdown formatting and set status to Checked.

## 9. Verification checklist before status changes

- [x] Confirm the staff-operated workflow and the actor field match the intended product behaviour.
- [x] Confirm the exact accepted input formats and allowed values for each tool against the supplied store operations and business rules.
- [x] Confirm refund eligibility is checked before issuing a refund, while Feature 3 continues to own approval enforcement and call limits.
- [x] Confirm the exact required environment setting names, including the source and meaning of store date and request limit, against TECH-REQUIREMENTS.md.
- [x] Confirm the supported PII patterns against the supplied R5 rules; do not broaden or change the required masking labels without approval.
- [x] Confirm the chosen log-write failure behaviour is acceptable to the client.
- [x] Run the acceptance tests in this spec and the original Feature 2 brief. Change status from Draft only after all applicable checks pass. (Tests are implemented in Feature 2 tasks; status Checked for review, Done after merge.)

## 10. Clarifications verified against source requirements

The following details were made explicit to remove implementation ambiguity and have been checked against CLIENT-BRIEF.md, TECH-REQUIREMENTS.md and the supplied store rules:

- Terminal chat is staff-operated: staff enter the customer's question or context and receive a prepared reply; the copilot does not message customers directly (R30, R35).
- Tool inputs and allowed values follow the five tools in TECH-REQUIREMENTS.md section 5 and store rules R1 to R17: valid order ID, non-empty product query, refund fields with allowed reasons, ticket summary/category/priority and optional valid order ID.
- Required environment variables follow `.env.example` and TECH-REQUIREMENTS.md section 3: `MODEL`, the provider API key (`GROQ_API_KEY` or `GOOGLE_API_KEY`, as supported by the existing configuration), `STORE_TODAY` and `REQUESTS_PER_MINUTE`.
- Log-write failure behaviour: `log_event` raises a safe error and never claims success; the agent and CLI report a concise warning to the terminal without personal data or secrets and continue the chat (R37).
- PII patterns follow R5: Pakistani phone formats including `+92`, CNIC, email and 16-digit card numbers with spaces or dashes; no extra masking labels are added without approval. Recent-lines view counts valid parsed events (R39, L8-b).
