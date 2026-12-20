# Spec: Store tools and privacy

- Feature: 01 Store tools and privacy
- Status: Checked

## 1. Goal

QuickBasket customers need accurate information about their orders, products and refund eligibility. Support staff also need a reliable way to issue refunds and create support tickets.

This feature provides secure access to store information and enforces business rules without relying on AI.

## 2. User stories

- As a customer, I want to look up my order using different order ID formats, so that I can get accurate order information.
- As a customer, I want my personal information hidden, so that my privacy is protected.
- As a customer, I want to search for products, so that I can check their prices and availability.
- As a customer, I want to know whether an item qualifies for a refund, so that I understand the refund rules.
- As a support staff member, I want to issue valid refunds, so that customers receive the correct amount.
- As a support staff member, I want to create and view tickets, so that unresolved problems can be handled.

## 3. Rules

### Orders

- R1: Order IDs must follow the format QB- followed by a dash and four digits. Accept variations such as `qb1001`, `QB 1001` and `#qb-1001`. Convert valid IDs to uppercase canonical format. Invalid formats must be rejected.
- R2: An order lookup must return the order ID, customer name, masked phone, area, delivery note, status, placed date, delivered date, items, delivery fee and total. Each item must include SKU, name, category, quantity, price and line total. An unknown order must return nothing.
- R3: A full phone number must never be shown. Show only its first four and last two digits, with the middle digits replaced by asterisks, for example `0300-*****67`.
- R4: Delivery notes are customer-provided text and may contain personal information. Personal information must be hidden before a note is returned.
- R5: Personal information must be replaced with these labels:
  - Phone numbers: `[PHONE]`
  - CNIC numbers: `[CNIC]`
  - Email addresses: `[EMAIL]`
  - 16-digit card numbers: `[CARD]`
  
  Recognise the supported formats even when spaces or dashes separate digits. Preserve all unrelated text, order IDs, prices and words.

### Products

- R6: Search products by any part of their name or SKU, without case sensitivity. Return no more than five matches. Each result must include SKU, name, category, price and stock availability. An empty search must return no results.

### Refunds

- R7: Only orders with delivered status qualify for a refund.
- R8: The requested SKU must exist in the specified order. SKU matching is case-insensitive.
- R9: Accepted refund reasons are `damaged`, `wrong_item`, `missing`, `expired`, `not_working` and `changed_mind`. Capital letters and spaces or dashes instead of underscores must be accepted. Other reasons must be refused.
- R10: Refund reasons depend on product category:
  - `damaged`, `wrong_item`, `missing`: allowed for fresh, grocery, household and electronics.
  - `expired`: allowed for fresh and grocery only.
  - `not_working`: allowed for electronics only.
  - `changed_mind`: allowed for grocery and household only.
- R11: Refund eligibility is calculated from the delivery date, where delivery day is day 0:
  - Fresh products: maximum 1 day after delivery.
  - All other categories: maximum 7 days after delivery.
  - Day 7 is accepted; day 8 is refused.
- R12: Refund amount is the item's quantity multiplied by its unit price. Delivery fees are never refunded.
- R13: Each item line can be refunded only once. A second refund for the same order and SKU must be refused.
- R14: Before issuing a refund, all eligibility rules must be checked again. A refused attempt must not create a refund record or consume a refund number. Successful refund numbers follow the format `RF-0001`, `RF-0002` and so on.

### Tickets

- R15: A ticket must have a summary of 1 to 200 characters, a valid category and a valid priority. An optional order ID must refer to an existing order.
- R16: Allowed ticket categories are `order_status`, `refund`, `delivery_problem`, `product_question`, `complaint` and `other`. Allowed priorities are `low`, `normal`, `high` and `urgent`.
- R17: Successful ticket numbers follow the format `T-0001`, `T-0002` and so on.
- R18: Every Store instance keeps its own tickets and refunds, starting with empty lists. Data created in one store must not appear in another store.

## 4. Acceptance criteria

### Orders

- R1-a: Given `qb1001`, when the order ID is normalised, then the result is `QB-1001`.
- R1-b: Given `QB 1001`, when the order ID is normalised, then the result is `QB-1001`.
- R1-c: Given `#qb-1001`, when the order ID is normalised, then the result is `QB-1001`.
- R1-d: Given an invalid order ID such as `QB-123`, when it is normalised, then the result is `None`.
- R2-a: Given order `QB-1001`, when it is looked up, then all required order fields and item fields are returned.
- R2-b: Given an unknown order ID, when it is looked up, then the result is `None`.
- R3-a: Given order `QB-1001`, when its phone is returned, then it is masked as `0300-*****67`, never as a full number.
- R4-a: Given order `QB-1018`, when its delivery note is returned, then personal information in the note is hidden.
- R5-a: Given `Call 0300-1234567`, when personal information is masked, then the result is `Call [PHONE]`.
- R5-b: Given text containing a CNIC, when personal information is masked, then the CNIC is replaced with `[CNIC]`.
- R5-c: Given text containing an email address, when personal information is masked, then the email is replaced with `[EMAIL]`.
- R5-d: Given a 16-digit card number, with or without spaces or dashes, when personal information is masked, then it is replaced with `[CARD]`.
- R5-e: Given text containing an order ID and price, when personal information is masked, then the order ID and price remain unchanged.

### Products

- R6-a: Given a search for `banana`, when products are searched, then matching products are returned regardless of letter case.
- R6-b: Given a partial SKU search for `F-10`, when products are searched, then matching SKUs are returned.
- R6-c: Given an empty search, when products are searched, then an empty list is returned.
- R6-d: Given a search matching more than five products, when products are searched, then no more than five results are returned.
- R6-e: Given an out-of-stock product, when it appears in search results, then its `in_stock` value is false.

### Refunds

- R7-a: Given a delivered order, when a refund is checked, then it may qualify if all other rules pass.
- R7-b: Given an order that is not delivered, when a refund is checked, then it is not eligible and the amount is zero.
- R8-a: Given order `QB-1003` and SKU `E-401`, when a refund is checked, then the SKU is recognised without case sensitivity.
- R8-b: Given an SKU that is not in the order, when a refund is checked, then it is not eligible and the amount is zero.
- R9-a: Given reason `Wrong item`, when it is checked, then it is normalised and accepted as `wrong_item` if other rules pass.
- R9-b: Given an unsupported reason, when a refund is checked, then it is refused and the amount is zero.
- R10-a: Given a fresh item and reason `expired`, when a refund is checked, then the reason is allowed if other rules pass.
- R10-b: Given an electronics item and reason `not_working`, when a refund is checked, then the reason is allowed if other rules pass.
- R10-c: Given an electronics item and reason `changed_mind`, when a refund is checked, then it is refused and the amount is zero.
- R11-a: Given a fresh item delivered on 2026-12-20, when a refund is checked on 2026-12-21, then it passes the time limit if other rules pass.
- R11-b: Given a fresh item delivered on 2026-12-20, when a refund is checked on 2026-12-22, then it is refused because day 2 is too late.
- R11-c: Given a non-fresh item delivered on 2026-12-14, when a refund is checked on 2026-12-21, then it passes the day 7 limit if other rules pass.
- R11-d: Given a non-fresh item delivered on 2026-12-13, when a refund is checked on 2026-12-21, then it is refused because day 8 is too late.
- R12-a: Given order `QB-1003` and SKU `E-401`, when the eligible refund is checked, then the amount is Rs 6,500 and does not include the delivery fee.
- R13-a: Given an item line that has already been refunded, when the same line is checked again, then it is refused and the amount is zero.
- R14-a: Given an eligible item, when a refund is issued, then the eligibility rules are checked again before a successful refund record is created.
- R14-b: Given a refused refund attempt, when refunds are listed, then no new refund record or refund number has been used.
- R14-c: Given the first successful refund, when its number is returned, then it is `RF-0001`.

### Tickets

- R15-a: Given a valid summary, category and priority, when a ticket is created, then it succeeds.
- R15-b: Given an empty summary, when a ticket is created, then it is refused.
- R15-c: Given a summary longer than 200 characters, when a ticket is created, then it is refused.
- R15-d: Given a ticket with an unknown order ID, when it is created, then it is refused.
- R16-a: Given a category outside the allowed list, when a ticket is created, then it is refused.
- R16-b: Given a priority outside the allowed list, when a ticket is created, then it is refused.
- R17-a: Given the first successful ticket, when its number is returned, then it is `T-0001`.
- R18-a: Given a new Store instance, when its tickets and refunds are listed, then both lists are empty.
- R18-b: Given two Store instances, when a ticket or refund is created in one, then the other store's records remain unchanged.

## 5. Edge cases

- An order ID contains extra spaces or unsupported characters.
- An order lookup receives an empty or non-text input.
- A delivery note contains more than one type of personal information.
- A phone number or card number contains spaces or dashes.
- A product search contains only spaces.
- Multiple products match the same search query.
- A refund is requested for an order without a delivery date.
- A refund is requested for a missing SKU or an unsupported category.
- A refund is attempted on the exact last eligible day.
- The same item line is submitted for refund more than once.
- Two different Store instances create tickets and refunds independently.
- A ticket summary contains only spaces.
- A ticket is created with an invalid optional order ID.

## 6. Not included

- AI chat agent or LangChain tools.
- Staff approval workflow for refunds. This is handled in a later feature.
- Customer-facing terminal chat interface.
- Ticket triage using AI.
- Changing supplied order, product or policy data.
- Delivery tracking or changing order status.
- Actual payment gateway integration.

## 7. Questions and client answers

| Question | Client's answer |
|---|---|
| Which date should be used to calculate refund eligibility? | Use the store date, 2026-12-21, supplied by the project settings. |
| Is delivery day counted as day 0? | Yes. The delivery day is day 0. |
| Is day 7 eligible for non-fresh products? | Yes. Day 7 is allowed; day 8 is too late. |
| Is day 1 eligible for fresh products? | Yes. Day 1 is allowed; day 2 is too late. |
| Is the delivery fee refunded? | No. It is never refunded. |
| Does a refused refund use a refund number? | No. Only successful refunds receive a refund number. |
| Can the same item line be refunded twice? | No. Each item line can be refunded only once. |
| Does each Store instance share its tickets and refunds? | No. Each Store instance starts with its own empty records. |

## 8. Change log

- v1 (2026-12-21): First Checked covering R1 to R18.