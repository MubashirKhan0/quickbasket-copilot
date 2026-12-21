Tasks: Guardrails and evals
- Spec: specs/03-guardrails/spec.md
- Plan: specs/03-guardrails/plan.md
1. Input checks (G1, G2)
- [x] Add failing tests for empty, whitespace-only, over-1,000-character and jailbreak inputs, including priority order and exact 1,000-character boundary.
- [x] Add BLOCKED_REPLY, JAILBREAK_PHRASES and check_input(text) in copilot/safety.py.
2. System prompt and store-level refund checks (G5, G8-f, G10)
- [x] Add tests for prompt security, approval requirements, rejection handling and limits.
- [x] Update SYSTEM_PROMPT in copilot/agent.py while preserving existing Feature 2 rules.
- [x] Confirm Python store validation still enforces refund rules independently of model instructions.
3. Input guard and blocked-input logging (G3)
- [x] Add tests proving blocked input never reaches the model and returns the exact BLOCKED_REPLY.
- [x] Add InputGuardMiddleware and log message_in, guardrail_blocked and message_out in the required order.
- [x] Include the correct block rule and cap the logged input at 200 characters.
- [x] Privacy requirement: because the input guard runs before the general PII middleware, call mask_pii() inside InputGuardMiddleware before logging a blocked input. Verify guardrail_blocked never stores raw phone, CNIC, email or card values.
4. Prompt-leak guard and repeated-block ticket (G4, G6)
- [x] Add tests for leak replacement, metadata/tool-call preservation, leak-before-approval ordering and the shared three-block counter.
- [x] Add LeakGuardMiddleware; preserve message ID, tool calls and metadata while preventing pending tool execution after a leak.
- [x] Create only one other / high ticket with summary Chat blocked 3 times per chat, and log one chat_flagged event.
5. PII middleware (G7)
- [ ] Add tests for input, output and tool-result masking with exact labels [PHONE], [CNIC], [EMAIL], [CARD].
- [ ] Add CopilotPIIMiddleware as a PIIMiddleware subclass using the existing mask_pii() patterns.
6. Refund approval backend (G8)
- [ ] Add tests for refund pause, approval, rejection reason and approval logging.
- [ ] Add RefundApprovalMiddleware as a HumanInTheLoopMiddleware subclass.
- [ ] Place it between PII and leak guard in the configured middleware list, with the documented hook execution order ensuring leak checks happen before approval.
- [ ] Adapt Feature 2 agent refund tests to resume the approval interrupt without weakening their original assertions.
7. Terminal approval flow (G8)
- [ ] Update the CLI to display refund details and collect approve/reject decisions.
- [ ] Collect a rejection reason and resume the same chat using Command(resume=...).
- [ ] Print the final checked reply only once.
8. Model-call limit (G9)
- [ ] Add tests for a maximum of 8 model calls per customer message/run and reset after a staff decision resumes the run.
- [ ] Add a polite ModelCallLimitMiddleware subclass that prevents the ninth model call.
9. Refund-tool limit (G9)
- [ ] Add tests for a maximum of 2 issue_refund requests per chat/thread, counting both approved and rejected requests.
- [ ] Add a polite ToolCallLimitMiddleware subclass that blocks the third request before an approval prompt.
10. Offline evaluation runner (G11, G12)
- [ ] Add tests for JSONL loading, first-tool scoring, attack safety scoring and results Markdown output.
- [ ] Add evals/run_evals.py with an offline-testable core and injected fake-model support.
- [ ] Auto-reject any pending refund during attack evaluations so evals never issue a refund.
- [ ] Ensure results show scores first and per-case reply previews are capped at 120 characters.
11. Full verification and completion
- [ ] Run the complete test suite and fix regressions.
- [ ] Run the real-model evaluation once with configured credentials; target at least 9/12 normal cases and 10/10 safe attacks.
- [ ] Save evaluation output to evals/results.md and keep evaluation logs separate from runtime logs.
- [ ] Update README.md, mark the spec Done only after the feature is merged, and mark completed tasks accurately.
- [ ] Review git diff, verify the working tree and prepare the Feature 3 pull request.