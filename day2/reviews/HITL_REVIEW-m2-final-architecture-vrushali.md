# HITL_REVIEW — m2-final-architecture

---

**Artefact:** `C:\Users\darshan.vishwakarma\Downloads\m2-final-architecture.md` (not yet in the repo)
**Reviewer:** `darshan`
**Date:** 2026-11-25
**Module:** `M2`
**Lab:** `lab-1` (architecture) / `lab-3` (handler, referenced)
**Baseline:** `AGENTS.md`, `docs/HITL_REVIEW_TEMPLATE.md`, `docs/service-boundary-6q.md`, `docs/LOGGING_CONTRACT.md`,
`docs/logging-contract.json`, `day2/prompts/m2-arch-variants.md` (requirements), `day2/data/refund_rules.json`

`Lnn` = line number in the artefact.

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                                         |
|----------------|-------|---------------------------------------------------------------------------------------------------------------------|
| Correctness    | 1     | Requirements silently changed (ordering "does not matter", 1,000/day); same-ticket double refund open; cited code/template absent |
| Security       | 2     | IAM auth + ARN-scoped role + SSE; but raw PII parked in SQS, "no public endpoint" overclaimed, no API resource policy, no PITR |
| Observability  | 1     | Good correlation_id design, but handled failures never raise Lambda `Errors`, SNS has no subscriber, CONFORMANT claim has no evidence |
| Scalability    | 2     | Decide-once conditional write + bounded single Lambda; SDK timeouts vs 5 s budget unsized; same-PNR race; no 10× test |
| Cost           | 2     | Right services, ~$0.25/month; but based on half the real volume and an outdated DynamoDB price; no cost per decision |
| **TOTAL**      | 8/15  |                                                                                                                     |

**Logging contract (from Day 2, mandatory):** `python3 day2/scripts/check_logs.py <log>` → **not evidenced**. L140/L146 claim
CONFORMANT, but no log file, handler or checker output is attached, and `day2/src/decide/app.py` does not exist in the repo.
*A non-conformant (or unproven) artefact scores at most 1 on Observability.*

**Verdict:** **REVISE** (total < 12 and Correctness, Observability < 2)

---

## What is good (keep it)

- One Lambda, no stream, no bus: a large simplification over the variants (L41, L136).
- Decide-once via conditional `PutItem`, replay returns the stored decision instead of recomputing (L91, L115).
- `AWS_IAM` auth and stage throttling on the API (L37, L61, L79).
- `correlation_id` read from `x-correlation-id`, validated against the contract regex, otherwise minted (L81).
- Deterministic rules with no Bedrock on the decision path; `Decimal`, `ROUND_HALF_UP`, amount kept as a string (L30, L109).
- Named resources with the `accelya-m2-<learner>-` prefix; explicit log retention; honest "not yet run" list (L148-L155).

---

## Per-dimension detail

### Correctness — `1/3`

**Anchors:** 3 matches spec + edge cases tested · 2 matches spec, happy path only · 1 matches spec but missing field or wrong API name · 0 doesn't compile / hallucinated APIs

**Evidence:**
- **C1 · L24 - ordering requirement dropped.** The prompt says *"yes per PNR - events for the same pnr must be processed in
  arrival order"*. The document says *"Ordering: does not matter"*, and it is not listed under "Confirmed decisions" (L27-L32).
  Failure mode: two concurrent requests for the same PNR (e.g. a re-issue and a cancellation) race in two Lambda
  instances; the later one can be decided and stored first. Fix: either record a stakeholder decision that per-PNR order is
  out of scope (who, when), or enforce it with a per-PNR item `PNR#<pnr>` holding `last_seq`, updated in the same
  `TransactWriteItems` with `ConditionExpression: last_seq < :seq`; an out-of-order event goes to `MANUAL_REVIEW`.
- **C2 · L23, L121 - volume halved.** Prompt: ~2,000/day. Document: ~1,000/day and 30,000 requests/month. Failure mode:
  cost and capacity numbers are off by 2×. Fix: 2,000/day, ~60,000/month.
- **C3 · L21, L89 - same ticket can be refunded twice.** Dedup is on `(pnr, event_id)`. Two different `event_id`s for one
  `ticket_number` both get `APPROVE`; `ticket_number` is not even stored. Fix: store `ticket_number`; add a guard item
  `TICKET#<ticket_number>` with `attribute_not_exists` in the same transaction; a second event for that ticket gets
  `MANUAL_REVIEW`.
- **C4 · L47, L91 - idempotency key is `(pnr, event_id)`, not `event_id`.** The same `event_id` sent with a different (or
  mistyped) `pnr` creates a second decision. Same `event_id` with a different payload silently returns the old decision.
  Fix: make `event_id` globally unique (guard item `EVENT#<event_id>`) and store a payload hash; a hash mismatch on replay
  returns 409 and logs WARNING `cancellation.conflict`.
- **C5 · L87, L91 - replay read can miss the item.** `GetItem` without `ConsistentRead=True` may not see an item written
  milliseconds earlier by a concurrent request; the handler then has neither a new nor a stored decision. Fix: use
  `ReturnValuesOnConditionCheckFailure=ALL_OLD` on the `PutItem` (no second call), or `GetItem(ConsistentRead=True)`.
- **C6 · L89 - decision item is missing settlement fields.** No `ticket_number`, `airline_code`, `fare_class`, `currency`,
  `rules_version`. Failure mode: the settlement team "sees every decision" but cannot reconcile it to a ticket or airline,
  and cannot tell which rule version produced it. Fix: add those attributes; `rules_version` comes from
  `refund_rules.json` (`"version": "1.0"`).
- **C7 · L7-L8, L144-L147 - cited implementation does not exist.** `day2/template.yaml` and `day2/src/decide/app.py` are
  not in the repo (branch `day1-darshan`; `day2/` contains only `src/cancellation/handler.py`). The smoke test was
  "throwaway, deleted" (L144). Failure mode: every "verified" claim is unreviewable. Fix: commit the template, handler and
  tests; attach `check_logs.py` output.
- **C8 · L3 - traceability.** "Option A, hardened" refers to the SQS-Standard option of the sample, while Option 1
  (SQS FIFO) was selected in `day2/outputs/m2-arch-variants-darshan.md`; the final design contains no queue on the main
  path. Fix: state which option it derives from and why the queue was removed (sync response confirmed, L32).
- **C9 · L107 - disruption refunds.** Peaks happen "after a flight disruption" (L23), i.e. involuntary cancellations, yet
  the rules treat every cancellation as voluntary (SAVER = 75%). Fix: open question to the business on
  `departure_status` values (e.g. `cancelled_by_airline`) and an involuntary rule, or route them to `MANUAL_REVIEW`.
- **C10 · L80 - input edge cases unspecified.** No list of what returns 400: invalid JSON, missing required field,
  numeric (float) `fare_amount`, negative amount, `fare_class` not `^[A-Z]$`, bad `pnr`. Fix: list them with the
  `error_type` each logs (e.g. `InvalidCancellation`), and test them (fixtures m-07, m-08 are the model).

### Security — `2/3`

**Anchors:** 3 ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged · 2 no wildcards; secrets via env; PII not addressed · 1 some wildcards · 0 `*` / hardcoded secrets

**Evidence:**
- **S1 · L100 - raw PII parked in SQS.** "Raw cancellation event as body (PII)". Fixture events include `passenger_name`
  and `contact_email`. Failure mode: a second PII store with 14-day retention and separate readers. Fix: send only the
  allow-listed fields the handler needs (no name, no email), or a reference to the request.
- **S2 · L113 - "no public endpoint" is not true.** A regional REST API is reachable from the internet; `AWS_IAM` makes it
  authenticated, not private. Failure mode: scorecard criterion "no public endpoints" judged on a false statement. Fix:
  either a private API (VPC endpoint + resource policy) or say "public, IAM-authenticated" and add an API resource policy
  allowing only the agent-portal role ARN.
- **S3 · L29, L79 - caller identity not named.** Any IAM principal in the account with `execute-api:Invoke` can call the
  API. Is the agent portal server-side (role) or browser-based (needs Cognito identity pool)? Fix: name the principal and
  scope `execute-api:Invoke` to `arn:aws:execute-api:us-east-1:<acct>:<api-id>/<stage>/POST/cancellations`.
- **S4 · L90, L101, L139 - Conditions missing.** Role actions are named and ARN-scoped (good) but no Conditions; the Lambda
  resource policy for API Gateway is not described. Fix: `lambda:InvokeFunction` for `apigateway.amazonaws.com` with
  `aws:SourceArn` = the method ARN; if a CMK is used, `kms:GenerateDataKey` on that key ARN only.
- **S5 · L31, L63 - settlement read access undefined.** "Queryable store" but no reader principal. Fix: a read role for
  the settlement team with `dynamodb:Query` on the GSI ARN only, plus `dynamodb:GetItem` on the table ARN.
- **S6 · L63 - decision store not protected.** No point-in-time recovery, no deletion protection. Failure mode: an
  accidental `DeleteItem`/stack delete loses settlement records. Fix: `PointInTimeRecoverySpecification: true`,
  `DeletionProtectionEnabled: true`, `DeletionPolicy: Retain`.
- **S7 · L61, L113 - API/logging leaks not closed.** API Gateway execution logging with "data trace" would log the body
  (name, email, fare). Fix: access logs only, `DataTraceEnabled: false`, `LoggingLevel: ERROR`.
- **S8 · L65 - SNS topic encryption and topic policy** not stated. Fix: `KmsMasterKeyId: alias/aws/sns` (or a CMK) and a
  topic policy allowing only `cloudwatch.amazonaws.com` with `aws:SourceArn` = the alarm ARNs.

### Observability — `1/3`

**Anchors:** 3 powertools Logger + correlation_id + EMF + classified errors · 2 JSON logs + classified errors; no metrics · 1 JSON logs only · 0 print / silent except

**Evidence:**
- **O1 · L54, L91 - the error alarm cannot fire for the main failure.** The handler catches the DynamoDB error, captures to
  SQS and returns 502. A caught exception does not count in Lambda `Errors`. If `SendMessage` also fails, the queue-depth
  alarm cannot fire either - the event is lost with no alarm. Fix: an EMF metric (or log metric filter on
  `level=ERROR`) `decide_failure_count`, alarm ≥1; plus API Gateway `5XXError` ≥1.
- **O2 · L54, L154 - alerts go nowhere.** The SNS topic has no subscriber, so "No failure is silent" (L66, L116) is false
  today. Fix: subscribe an email/chat endpoint in the template (parameter, not hard-coded).
- **O3 · L50-L52, L67 - CloudWatch Logs used as the audit trail.** The contract forbids logging fare or refund amounts
  (`refund_amount` is not in `logging-contract.json` `optional`), so the "audit" line cannot carry the amount; logs are
  deletable and kept 90 days. Fix: DynamoDB (with PITR) is the system of record; logs are operational only. If a
  tamper-evident audit is required, export to S3 with Object Lock (and state retention, e.g. per settlement policy).
- **O4 · L140, L146 - CONFORMANT not evidenced** (see header). Fix: commit the captured log file and the checker output.
- **O5 · L117 - no metrics.** Anchor 3 needs EMF: decisions by `decision`, `MANUAL_REVIEW` count, replay count, duration.
  Optional X-Ray active tracing on API Gateway and Lambda.
- **O6 · L81 - boundary names** not listed. Fix: `apigw->lambda`, `lambda->dynamodb`, `lambda->sqs`, `internal`.

### Scalability — `2/3`

**Anchors:** 3 idempotent + bounded + maintainable + tested at 10× · 2 idempotent + bounded; maintainability OK · 1 idempotent only · 0 unbounded / non-idempotent / over-abstracted

**Evidence:**
- **P1 · L42, L88 - timeout budget unsized.** 5 s function timeout, "SDK timeout a few seconds". Default botocore retries
  (with backoff) on a throttled DynamoDB call can consume the whole 5 s, so the SQS capture never runs and the request
  times out with nothing captured. Fix: `botocore.config.Config(connect_timeout=1, read_timeout=2, retries={"max_attempts": 2, "mode": "standard"})`,
  leaving ≥1.5 s for the capture path; state the numbers.
- **P2 · L42 - 128 MB.** Python + boto3 at 128 MB has slow cold starts (CPU scales with memory) against a "< 2 s" target
  (L77). Fix: 256-512 MB and measure; still far under 2048 MB.
- **P3 · L119 - throttle "absorbs" retry storms.** Stage throttling rejects with 429; it does not absorb. Fix: document
  the client contract: 429/503 → retry with backoff and the same `event_id`; consider Lambda reserved concurrency to cap
  blast radius.
- **P4 · L48 - GSI key `decision_date`** puts every write of a day into one GSI partition. Fine at 50/min (≈1 WCU/s),
  but say so; shard as `decision_date#<0-9>` if volume grows 100×.
- **P5 · L153, L102 - failure queue has no consumer or runbook.** After 14 days captured events are deleted. Fix: a
  written redrive procedure (or the small reprocessor) and an age-of-oldest-message alarm below 14 days.
- **P6 · L144 - no load or 10× test.** Fix: replay fixtures at 10× peak (≈500/min) in the sandbox (no Bedrock calls needed).

### Cost — `2/3`

**Anchors:** 3 workload-appropriate + sampled + cost-per-record measurable · 2 workload-appropriate; no sampling discipline · 1 workload-appropriate; cost not considered · 0 wrong service

**Evidence:**
- **K1 · L121 - wrong volume** (30,000 instead of ~60,000 requests/month); total roughly doubles to ~$0.50.
- **K2 · L127 - DynamoDB price.** $1.25/M WRU is the pre-November-2024 on-demand price; the current list price is lower
  (verify on the pricing page). Minor in absolute terms.
- **K3 · L130-L132 - no cost per decision.** State it (≈ $8 per million decisions at list price, all services) so it can be
  measured against the bill.
- **K4 · L61 - REST vs HTTP API.** HTTP API is cheaper and supports IAM auth; REST is justified here only by stage
  throttling, resource policies and request validation - say that explicitly.

---

## Missing conversations (raise before merge)

1. Per-PNR ordering: was it really dropped, and by whom? (C1)
2. Disruption / involuntary cancellations: which rule applies? (C9)
3. Granularity: per ticket, per coupon or per PNR; what counts as a double refund for a multi-passenger PNR? (C3)
4. Who reviews `MANUAL_REVIEW`, where is the final outcome recorded, and what is the SLA?
5. Settlement read path and audit retention (90 days of logs vs regulatory retention; GDPR erasure vs immutable audit). (O3, S5)
6. Agent portal identity: server-side role or browser user? (S3)
7. Currency: fixtures are INR; are 0- or 3-decimal currencies possible? (C6)

---

## If REVISE: what to change

1. **Correctness** — Restore or formally waive per-PNR ordering (C1); fix volume to 2,000/day (C2); add `ticket_number` and
   `event_id` guard items in one `TransactWriteItems` (C3, C4); `ReturnValuesOnConditionCheckFailure=ALL_OLD` (C5); store
   `ticket_number, airline_code, fare_class, currency, rules_version` (C6); commit `template.yaml`, `app.py` and tests (C7).
2. **Security** — Strip PII before the failure queue (S1); correct the "no public endpoint" claim or make the API private,
   and add a resource policy for the portal role (S2, S3); `aws:SourceArn` on the Lambda resource policy (S4); settlement
   read role (S5); PITR + deletion protection (S6); `DataTraceEnabled: false` (S7).
3. **Observability** — EMF/metric-filter alarm on handled failures and API `5XXError` (O1); subscribe the SNS topic (O2);
   DynamoDB as system of record, logs operational only (O3); attach checker output (O4); EMF decision metrics (O5).
4. **Scalability** — Explicit botocore timeouts/retries within the 5 s budget (P1); 256 MB+ (P2); client retry contract
   (P3); failure-queue runbook and age alarm (P5); 10× replay test (P6).
5. **Cost** — Recompute at 60,000/month with current prices and state cost per decision (K1-K3).

**Next iteration prompt addition:** `Keep the requirements from the prompt verbatim (2,000/day; per-PNR arrival order; exactly once per event_id; no double refund per ticket_number) and list any requirement you change under "Confirmed decisions" with the reason. Make the decision write a single TransactWriteItems guarded on event_id and ticket_number. Store ticket_number, airline_code, fare_class, currency and rules_version on the decision. Give explicit SDK timeouts and retries that fit inside the Lambda timeout. Alarm on handled failures, not only on Lambda Errors. Never put passenger_name or contact_email in any queue. Every "verified" claim must cite a committed file or command output.`

---

*Pass bar: ≥12/15 AND every dim ≥2.*
