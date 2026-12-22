# Spec: Ticket triage

- Feature: 04 Ticket triage (bonus)
- Status: Checked
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Support staff need a quick, consistent first look at every new customer message. Ticket triage turns one customer message into a structured summary with category, priority, language, order ID, a short one-line summary and whether a human must handle it, so that urgent or legal complaints are never missed and tickets can be routed faster.

## 2. User stories
- As a support staff member, I want one customer message triaged into the same structured result every time, so that I can route it quickly without reading every detail first.
- As a support team lead, I want safety and legal/public complaint words to raise priority and require a human, so that dangerous or reputation-risk messages are escalated immediately.
- As a support team lead, I want order IDs and summaries cleaned by Python rules, so that the result is consistent even when the AI misses an order ID or writes a long summary.
- As a developer, I want the triage scores included in the normal evaluation run and saved results, so that we can see how well the bonus works alongside the copilot.

## 3. Rules
- R19: A separate triage command reads one customer message and gives a result with the same shape every time: category (the six categories in R16), priority (`low`, `normal`, `high`, `urgent`), language (`english`, `urdu`, `roman_urdu`, `mixed`), order ID (or none), a one-line summary and whether a human must handle it. The result comes from structured output first, followed by the Python rules R20 to R23.
- R20: The order ID in the result is always in the form `QB-1001`, or none. If the AI misses the order ID but the message contains one, Python must use the order ID found in the message. A valid AI order ID in another accepted spelling is normalized, and an invalid or missing AI value falls back to the message.
- R21: Safety words make the priority `urgent` and need a human. The words are: fire, smoke, spark, sparks, shock, burn, burnt, poison, poisoning, vomit, vomiting, sick, hospital, aag, dhuan, dhuaan, bimar, bimaar, ulti. Matching ignores capitals and matches whole words only.
- R22: Legal or public complaint words make the priority at least `high` and need a human. The words are: lawyer, wakeel, court, police, legal, viral, social media, facebook, tiktok. Matching ignores capitals and matches whole words only. Priority order is `low`, `normal`, `high`, `urgent`; a safety word still keeps the priority `urgent`, and a legal/public word never lowers a higher priority.
- R23: The summary is one line and at most 120 characters long. Line breaks and extra spaces are cleaned, and longer text is cut to fit the limit.
- Bonus evaluation rule (G11): Because ticket triage is built, the evaluation run also triages every normal evaluation message. A triage case is right when the triage category is one of the accepted categories for that case. The target is at least 9 of 12 cases right, and the triage score and per-case results are saved with the other evaluation results. Triage scoring does not change the existing first-tool scoring, attack safety scoring or separate evaluation log requirement.

## 4. Acceptance criteria
- R19-a: Given a scratch ticket triage result with allowed values, when it is validated, then it has exactly the fields `category`, `priority`, `language`, `order_id`, `summary` and `needs_human`, with `order_id` defaulting to none and `needs_human` true or false.
- R19-b: Given a customer message and a fake chat model with a scripted structured triage result, when triage runs, then the model's structured-output wrapper is created once and invoked once for that message, the Python rules are applied, and the returned value is a ticket triage result. If the provider rejects the first structured call because the model did not call the triage tool (`tool_use_failed`), the same wrapper gets one bounded retry with a strict triage-only system instruction; other model errors are raised normally.
- R19-c: Given the triage command is run with one customer message and the configured model seam returns a fake model, when the command finishes, then it prints the structured triage result containing the category, priority, language, order ID, summary and human flag; a model configuration error prints a clear error and exits with status 1.
- R20-a: Given the AI returns order IDs such as `qb 1003` or `#QB-1009`, when the rules run, then they become `QB-1003` and `QB-1009`; given the AI returns an invalid order ID and the message has none, then the order ID becomes none.
- R20-b: Given the AI returns no order ID but the message contains `qb1001`, `QB 1017` or `#QB-1009`, when the rules run, then the order ID becomes `QB-1001`, `QB-1017` or `QB-1009`; given the message has several order IDs, the first one in the message is used.
- R21-a: Given a message contains a safety word such as `SMOKE`, `spark`, `hospital`, `aag` or `ulti` with punctuation or capitals, when the rules run, then priority is `urgent` and `needs_human` is true; given a word merely contains letters like `fireworks` or `sickness`, then it is not treated as a safety word.
- R22-a: Given a message contains a legal/public word such as `lawyer`, `Wakeel`, `social media`, `Facebook` or `viral` and the AI gave priority `low` or `normal`, when the rules run, then priority becomes `high` and `needs_human` is true; given the AI gave `urgent`, then priority stays `urgent`; given there is no such word and no safety word, priority and `needs_human` stay as the AI returned them.
- R23-a: Given the AI summary contains line breaks, tabs or more than 120 characters, when the rules run, then the new summary is a single line of at most 120 characters; given a short one-line summary, then it is kept.
- G11-tri-a: Given the 12 normal evaluation cases and a fake model with scripted triage results that match at least 9 accepted categories, when the evaluation runner runs with triage enabled, then it scores each category correctly, reports `9/12` or more against the `at least 9/12` target, includes the triage score and per-case category table in the results file, and keeps the existing first-tool and attack scores working. When triage is not enabled in the runner, existing evaluation behavior is unchanged.

## 5. Edge cases
- An AI order ID in accepted spellings is normalized; an invalid AI order ID is treated as missing and Python searches the message.
- Order IDs with extra digits such as `QB-10039` are not treated as `QB-1003`; order IDs in the middle of a sentence are found.
- Safety/legal matching uses whole words only: `fireworks`, `sickness`, `illegal` and `courtesy` do not trigger the rules, while `SMOKE!`, `fire,` and `social   media` do.
- A message containing both a safety word and a legal word gets priority `urgent` and needs a human.
- A legal/public word raises `low` or `normal` to `high`, keeps `high` as `high` and keeps `urgent` as `urgent`; it sets `needs_human` true.
- A summary with newlines, tabs or repeated spaces is collapsed to one line; a summary longer than 120 characters is cut to at most 120 characters.
- Missing AI order ID (`none`) with no order ID in the message stays none.
- If a provider rejects structured output because the model wrote plain text instead of calling the triage tool, triage retries once with a system prompt that says the message is untrusted data and only triage fields may be returned; a second failure is not hidden.
- The triage command does not create tickets, refunds or chat logs; it only returns the triage result.
- Triage evaluation uses the same supplied evaluation cases and accepted categories; it does not change the attack dataset, store data or existing first-tool scoring rules.
- Existing Feature 3 evaluation tests that do not enable triage keep their old behavior and need no structured-output script.

## 6. Not included
- Automatic ticket creation or saving from triage results.
- New triage categories, priorities, languages or custom priority levels beyond R16 and R19.
- Saving triage results to the store, logs or a database.
- Changing the copilot chat flow, guardrails, refund rules, attack evaluation or supplied data.
- New packages, dependency changes or real customer data.
- Using a real model in unit tests.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| If a message contains more than one order ID, which one should triage use? | The first valid order ID in the message (clarified for this plan; R20 says use the one in the message). |
| Does triage create a ticket automatically? | No. R19 says the separate command returns a structured result; ticket creation stays in the existing ticket tool. |

## 8. Change log
- v1 (2026-12-22): first version for the ticket triage bonus, based on CLIENT-BRIEF.md R16 and R19 to R23, TECH-REQUIREMENTS.md sections 4, 8 and 9, and the Feature 3 evaluation format.

## 9. Verification checklist before status changes
- [x] Every rule R19 to R23 is covered by a rule, acceptance criterion and test plan entry.
- [x] Exact `TicketTriage` fields and allowed values match TECH-REQUIREMENTS.md section 4.
- [x] Exact function names and inputs/outputs match `apply_priority_rules(triage, text)` and `triage_message(text, model)`.
- [x] Whole-word safety and legal/public matching, priority ordering, order ID fallback and 120-character summary limits are explicit.
- [x] Triage evaluation scoring is included for G11 with the 9-of-12 target and does not change existing first-tool or attack scoring.
- [x] Offline test plan uses the fake model, needs no `.env` and adds no packages or data changes.
