# HITL_REVIEW — m2-arch-revised-kshitij

---

**Artefact:** `day2/outputs/m2-arch-revised-kshitij_vishal.md` (Refund decision architecture, revised)
**Designer:** Kshitij (`kshitij123`)
**Reviewer:** Vishal
**Date:** 2026-11-25
**Module:** M2
**Lab:** Architecture design (refund decision)

**Inputs checked against:**
- `AGENTS.md`
- `docs/LOGGING_CONTRACT.md` and `docs/logging-contract.json` v1.1
- `docs/service-boundary-6q.md`
- `day2/src/cancellation/handler.py` (spec docstring)
- `day2/data/refund_rules.json`
- `day2/data/expected_decisions.json`
- `day2/tests/run_and_check.py`

**Line references:** "L" numbers point into the artefact.
**Marker:** † = AWS behaviour stated from memory; check it in the AWS docs before acting on it.

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim) |
|----------------|-------|-----------------------------|
| Correctness    | 1     | Strong idempotency design, but it doesn't match the lab spec. Only `R-SAVER` (fare class K) is implemented although `refund_rules.json` defines 6 rules. m-07/m-08 are acked instead of returned in `batchItemFailures`. The ticket guard locks tickets on MANUAL_REVIEW |
| Security       | 2     | Named verbs on ARN-scoped resources, no `*`, config from env vars, explicit role and log group. But: no `Condition`s, no queue/DLQ resource policies, the dashboard reader needs actions that don't scope to an ARN, and data isn't classified (PII not tagged) |
| Observability  | 2     | Sample lines **CONFORMANT** with contract v1.1. Every error path is classified with `boundary` + `error_type`. Metrics come from metric filters. But the alarms have no action (nobody is notified), and the `service` value differs from the spec |
| Scalability    | 2     | Idempotent at event and ticket level, batches of 10, `MaximumConcurrency` 5, visibility at 6× the timeout, failure-scenario table. 10× is estimated on paper only, with no load test |
| Cost           | 2     | Right services for 60k/month (SQS Standard, one Lambda, on-demand DynamoDB, no Kinesis or Aurora). Itemised model, arithmetic checks out (≈ $5.50). No per-event cost metric and no log-volume discipline |
| **TOTAL**      | **9/15** | |

**Logging contract (from Day 2, mandatory):** `python3 day2/scripts/check_logs.py`, run on the 3 sample lines (L325–332) plus 2 lines built from the §8.2 outcome matrix (`cancellation.duplicate_ticket`, `cancellation.invalid_input`), gives **CONFORMANT / 0 violations**.
*This is a design, so there are no runtime logs yet. Re-run on real Lambda output before merge.*

**Verdict:** **REVISE**. Total 9 < 12, and Correctness 1 < 2.

---

## Per-dimension detail

### Correctness — `1/3`

**Anchors:** 3 matches spec + edge cases tested · 2 matches spec, happy path only · 1 matches spec but missing field / wrong API · 0 doesn't compile / hallucinated APIs

**What is good:**
- The `TransactWriteItems` with no prior read (L188–195) closes the check-then-write race.
- The outcome matrix (L199–211) covers redelivery, a timeout after the write, a conflicting `event_id`, and a transaction conflict.
- Decimal + ROUND_HALF_UP with `parse_float=Decimal` (L147, L152).
- Acceptance tests 1–9 (L557–565) cover real edge cases.

**Defects:**

1. **Rules incomplete against the spec.**
   - **Where:** L42 (Q3), L139–142.
   - **Problem:** "Only R-SAVER is given" is wrong. `day2/data/refund_rules.json` defines R-NOSHOW, R-DEPARTED, R-FLEX, R-BUSINESS, R-SAVER and R-UNKNOWN, with fare families (SAVER = K, L, Q, V).
   - **Failure mode:** evt-1001 (Y, should be FLEX APPROVE 8450.00) and evt-1003 (no-show, should be REJECT) both come out `MANUAL_REVIEW R-NORULE`. Fare class L/Q/V saver tickets also go to manual review. `run_and_check.py` check 2 fails.
   - **Fix:** load the full rule table from `refund_rules.json` (or an env-configured copy), in the stated evaluation order.
2. **Invalid messages handled against the spec.**
   - **Where:** L117–128, L207–208.
   - **Problem:** the handler spec says an invalid-JSON body (m-07) or a missing required field (m-08) **must** be returned in `batchItemFailures` with one ERROR record carrying `error_type`. The design instead acks m-07 after a manual `SendMessage` to the DLQ, and turns m-08 into `MANUAL_REVIEW R-INVALIDINPUT` at WARNING.
   - **Failure mode:** `run_and_check.py` check 3 fails.
   - **Fix:** follow the spec. If MANUAL_REVIEW for bad fields is preferred, raise it as a spec change first, and don't diverge silently.
3. **Handler output missing `decisions`.**
   - **Where:** L213.
   - **Problem:** the handler returns only `batchItemFailures`. The spec output also needs `decisions: [{event_id, decision, refund_rule_id, refund_amount}]`.
   - **Failure mode:** check 2 cannot see any decision.
   - **Fix:** return both keys.
4. **Ticket guard on MANUAL_REVIEW locks out corrections.**
   - **Where:** L41 (Q2), L173, L191.
   - **Problem:** the guard is taken for every MANUAL_REVIEW, including `R-INVALIDINPUT` and `R-NORULE`.
   - **Failure mode:** the producer corrects a bad field and resends with a new `event_id`, and gets `REJECT R-DUPTICKET`. No design element ever resolves a MANUAL_REVIEW or releases the guard.
   - **Fix:** take the guard only on APPROVE, or add a resolve path (who resolves, how the guard is released).
5. **Invalid `ticket_number` still keys the guard.**
   - **Where:** L119, L207.
   - **Problem:** an invalid or missing `ticket_number` still goes "through the normal transaction" (L207), so the guard key is `TICKET#<garbage>`.
   - **Failure mode:** all events missing `ticket_number` share one guard key, so the second one is rejected as a duplicate.
   - **Fix:** skip the ticket guard when `ticket_number` fails validation.
6. **Requirements can't be traced to their source.**
   - **Where:** L18–19, L4.
   - **Problem:** R3 (2,000/day) and R4 ("ordering not required") cite `m2-arch-variants-kshitij123.md`, which is not in the repo. The repo prompt `day2/prompts/m2-arch-variants.md` says 4,000/day and **ordering per pnr: yes**.
   - **Failure mode:** if the repo prompt is the one that applies, choosing SQS Standard (L82) breaks the ordering requirement.
   - **Fix:** commit the source prompt, or reconcile the requirements.

---

### Security — `2/3`

**Anchors:** 3 ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged · 2 no wildcards; secrets via env; PII not addressed · 1 some wildcards · 0 `*` / hardcoded secrets

**What is good:**
- One function role with 4 ARN-scoped statements (L293–315).
- Explicit log group, so no `AWSLambdaBasicExecutionRole` (L86).
- Env-var config (L444–449).
- Synthetic data only.
- The settlement reader can Query only (L283).

**Gaps that hold it at 2:**
1. **No `Condition` anywhere.**
   - No `aws:SecureTransport` deny on the queues.
   - No queue policy limiting `sqs:SendMessage` to the producer (L229 describes it, but there's no `AWS::SQS::QueuePolicy` in §12).
   - No trust conditions on `settlement-reader`; its trust policy and principal are not defined.
2. **The dashboard needs actions that can't be limited to an ARN.**
   - **Where:** L284.
   - **Problem:** `cloudwatch:GetDashboard` alone cannot render the dashboard. Its metric widgets need `cloudwatch:GetMetricData`, which does not support resource-level permissions†, and the Logs Insights widget needs `logs:StartQuery` / `logs:GetQueryResults` on the log group.
   - **Failure mode:** either the settlement team sees a blank dashboard, or someone adds `Resource: "*"`, which breaks AGENTS L19.
   - **Fix:** list those actions, and justify the single unavoidable `*` as a documented exception, or drop the dashboard route for the settlement team and keep the GSI query.
3. **PII and sensitive data not classified.**
   - `fare_amount`/`refund_amount` sit in DynamoDB (L165). The DLQ keeps raw bodies for 14 days (L382), readable by any principal with `sqs:ReceiveMessage`.
   - There are no data-classification tags and no DLQ access restriction.
4. **Unverified permission:** L317 notes that `ReturnValuesOnConditionCheckFailure: ALL_OLD` may need `dynamodb:GetItem`. Resolve this before build, not in the sandbox.

---

### Observability — `2/3`

**Anchors:** 3 powertools Logger + correlation_id + EMF + classified errors · 2 JSON logs + classified errors; no metrics yet · 1 JSON logs only · 0 `print` / silent except

**What is good:**
- Sample lines conform to contract v1.1, checked with the real checker.
- `correlation_id` is on every line and on the decision record.
- Each outcome has its own `message` (L199–211).
- `type(e).__name__`, never `str(e)` (L210).
- Choosing metric filters over EMF is correct: EMF adds `_aws` keys the contract rejects (L85).

**Gaps:**
1. **Anchor 3 needs Powertools + EMF.** Both are Day 4 items, and EMF conflicts with the contract today. The metric filters partly make up for it, so this scores 2 with credit noted.
2. **Alarms notify nobody.**
   - **Where:** L355–361, Q5.
   - **Failure mode:** a quarantined message or a stuck backlog shows on a dashboard nobody is watching, and decisions are missing from settlement without anyone knowing.
   - **Fix:** add an SNS topic (email parameter) as the alarm action now.
3. **`service` value differs from the spec.**
   - **Where:** L100, L448.
   - **Problem:** `accelya-m2-kshitij123-refund`. The handler spec and `run_and_check.py` use `accelya-m2-cancellation`.
   - **Failure mode:** queries and metric filters written against the spec's service miss these lines.
   - **Fix:** use the spec value. The learner goes in `learner_id`, which is an allowed key.
4. **Log retention.**
   - **Where:** L420.
   - **Problem:** 30 days, against the course's 7-day sandbox norm.
   - **Fix:** make it a parameter.

---

### Scalability — `2/3`

**Anchors:** 3 idempotent + bounded memory + maintainable + tested at 10× · 2 idempotent + bounded; maintainability OK · 1 idempotent only · 0 unbounded / non-idempotent / over-abstracted

**What is good:**
- Event- and ticket-level idempotency.
- Batch ≤ 10, batching window 5 s, `MaximumConcurrency` 5 (L456–458).
- Visibility 180 s ≥ 6× the timeout (L389).
- Bounded SDK timeouts (L217).
- One plain Lambda.
- Failure-scenario table (L476–487).

**Gaps:**
1. **No 10× load test.** §15 (L552) estimates 10× cost, but §16 has no load test. 10× is about 500/min in a peak, which `MaximumConcurrency` 5 most likely handles, but it is not shown.
2. **One ticket retried concurrently.** Retrying a `TransactionConflict` on the same ticket waits the full 180 s visibility each time. With 5 receives, a hot ticket in a disruption takes about 15 min to reach REJECT. That is acceptable, but make it an explicit choice.

---

### Cost — `2/3`

**Anchors:** 3 workload-appropriate service + sampled where applicable + cost-per-record measurable · 2 workload-appropriate; no sampling discipline · 1 appropriate; cost not considered · 0 wrong service

**What is good:**
- Right-sized services.
- Itemised model with formulas (L537–548). I re-added it and the total is $5.50.
- Fixed costs (observability ≈ $4.80) are separated from variable costs.
- SNS was removed because nothing consumed it.

**Gaps:**
1. No cost-per-event figure or metric. It works out to about $0.00009 per event, but nothing measures it.
2. Each event writes 3 INFO lines. There is no DEBUG-off or sampling rule for high-volume runs.
3. The dashboard is counted at $3 "or free". Pick one; it depends on the account's dashboard count.

---

## If REVISE: what to change

1. **Correctness:** implement the full `refund_rules.json` table: fare families and the order R-NOSHOW → R-DEPARTED → family → R-UNKNOWN.
2. **Correctness:** follow the handler spec. Put m-07/m-08 in `batchItemFailures` with one ERROR line (`error_type`), and return `decisions` with `batchItemFailures`.
3. **Correctness:** take the ticket guard on APPROVE only, and skip it when `ticket_number` is invalid. Or define how MANUAL_REVIEW is resolved and the guard released.
4. **Correctness:** reconcile R3/R4 with `day2/prompts/m2-arch-variants.md` (4,000/day, ordering per pnr). If ordering applies, revisit SQS Standard.
5. **Security:** add queue policies (producer-only send, TLS deny, DLQ reads restricted), a trust policy for `settlement-reader`, and the real dashboard read actions, with any unavoidable `*` documented as an exception.
6. **Observability:** add SNS alarm actions, `service = accelya-m2-cancellation`, and a log-retention parameter.
7. **Scalability:** add a 10× load test (about 500/min for 10 min) to §16.
8. **Cost:** report the cost per 1,000 events, and state the log-sampling rule.

Items 1–3 alone would likely bring Correctness to 2–3. With items 5–6, the expected score is about 12–13/15 (PASS).

**Next iteration prompt addition:**
> Implement every rule in `day2/data/refund_rules.json` in its stated evaluation order. Follow the error and output contract in the `day2/src/cancellation/handler.py` docstring exactly: invalid or missing-field records go to `batchItemFailures` with one ERROR line carrying `error_type`, and the handler returns both `batchItemFailures` and `decisions`. Take the ticket guard only for APPROVE. Use `service = "accelya-m2-cancellation"`. Every alarm must have an SNS action.

---

*Pass bar: ≥12/15 AND every dim ≥2.*
