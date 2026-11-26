# HITL_REVIEW — m2-arch-revised-kshitij (independent review, v2)

---

**Artefact:** `day2/outputs/m2-arch-revised-kshitij_vishal.md` (Refund decision architecture, revised)
**Designer:** Kshitij (`kshitij123`)
**Reviewer:** Vishal (draft prepared with Claude; the reviewer confirms every finding before it is used)
**Date:** 2026-11-25
**Module:** M2
**Lab:** Architecture design (refund decision)

**Independence:** built from the repo sources and the artefact only. It does not use any earlier review of this artefact.

**Sources:**
- `AGENTS.md`
- `docs/LOGGING_CONTRACT.md`, `docs/logging-contract.json` v1.1
- `docs/service-boundary-6q.md`
- `day2/src/cancellation/handler.py` (spec docstring)
- `day2/data/refund_rules.json`
- `day2/data/cancellation_events.json` (10 fixtures)
- `day2/data/expected_decisions.json`
- `day2/tests/run_and_check.py`
- `CLAUDE.md` (Day 1 sandbox notes)

**Notation:**
- "L" numbers refer to lines in the artefact.
- **†** marks AWS service limits or behaviour stated **from memory**. No AWS documentation was consulted for this review, so check every † item in the AWS docs before acting on it.

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim) |
|----------------|-------|-----------------------------|
| Correctness    | 1     | Replaying the design's rules and validation on the 10 spec fixtures reproduces **1 of 10** expected outcomes. Both error-contract fixtures (m-07, m-08) are handled against the spec |
| Security       | 2     | No wildcards, ARN-scoped verbs, env-var config. But no `Condition`s or queue policies, an IAM log ARN that is probably malformed†, and a dashboard-reader role that cannot work as written† |
| Observability  | 2     | All 10 log lines built from the outcome table are CONFORMANT, and errors are classified. But alarms notify nobody, none sets missing-data handling, the `service` value differs from the spec, and log delivery depends on the IAM defect |
| Scalability    | 2     | Idempotent at event and ticket level, bounded batches and concurrency. But the 30 s timeout is not budgeted for a slow DynamoDB, and there is no 10× test |
| Cost          | 2     | Right services for the workload. The arithmetic re-adds to $5.50. No cost-per-event measurement or log-sampling rule |
| **TOTAL**      | **9/15** | |

**Logging contract (from Day 2, mandatory):** `python3 day2/scripts/check_logs.py` on 10 log lines built from the §8.2 outcome matrix → **CONFORMANT / 0 violations**. Rule ids `R-SAVER`, `R-NORULE`, `R-DUPTICKET`, `R-INVALIDINPUT` and the service value all match the contract patterns (`R-INVALIDINPUT` is exactly 12 letters, the maximum).
*This is a design, so no real Lambda output exists yet. Re-run the checker on real logs before merge.*

**Verdict:** **REVISE**. Total 9 is below 12, and Correctness 1 is below 2.

---

## What I executed (evidence)

I wrote a script that applies the design's §5 validation and §6 rule table to the 10 repo fixtures and compares each result with `expected_decisions.json`.

| Fixture | Expected (spec) | Design outcome | |
|---|---|---|---|
| m-01 | APPROVE R-FLEX 8450.00 | MANUAL_REVIEW R-NORULE 0.00 | FAIL |
| m-02 | APPROVE R-SAVER 3090.00 | APPROVE R-SAVER 3090.00 | OK |
| m-03 | REJECT R-NOSHOW 0.00 | MANUAL_REVIEW R-NORULE 0.00 | FAIL |
| m-04 | APPROVE R-BUSINESS 68990.50 | MANUAL_REVIEW R-NORULE 0.00 | FAIL |
| m-05 | REJECT R-DEPARTED 0.00 | MANUAL_REVIEW R-NORULE 0.00 | FAIL |
| m-06 | MANUAL_REVIEW R-UNKNOWN 0.00 | MANUAL_REVIEW R-NORULE 0.00 | FAIL (rule id) |
| m-07 | in `batchItemFailures` + ERROR log | acked after a DLQ send | FAIL |
| m-08 | in `batchItemFailures` + ERROR log | acked as MANUAL_REVIEW R-INVALIDINPUT | FAIL |
| m-09 | APPROVE R-SAVER 925.58 | MANUAL_REVIEW R-NORULE 0.00 | FAIL |
| m-10 | APPROVE R-FLEX 9999.99 | MANUAL_REVIEW R-NORULE 0.00 | FAIL |

**Result: 1/10 match.** Also: 0 of the 10 fixtures carry a `contract_version` attribute (see C5).

---

## Per-dimension detail

### Correctness — `1/3`

**Anchors:** 3 matches spec + edge cases tested · 2 matches spec; happy path only · 1 matches spec but missing field or wrong API name · 0 doesn't compile / hallucinated APIs

**What is good:**
- One `TransactWriteItems` with no prior read closes the check-then-write race (L188–195).
- The outcome matrix (L199–211) covers redelivery, timeout-after-write, conflicting `event_id` and a transaction conflict.
- Decimal + ROUND_HALF_UP with `parse_float=Decimal` (L147, L152).
- Acceptance tests 1–9 (L555–565) are well chosen.

**Defects:**

| # | Sev | Line | Defect | Failure mode | Fix |
|---|---|---|---|---|---|
| C1 | **Blocker** | L42, L139–142 | Only `R-SAVER` (class K, scheduled, no_show false) is implemented, on the stated ground that it was "the only rule given". `refund_rules.json` defines 6 rules with fare families (SAVER = K, L, Q, V). The fallback id is `R-NORULE`; the spec's is `R-UNKNOWN` | 8 of 10 fixtures get the wrong outcome (table above); even m-06, which matches in decision, has the wrong rule id. `run_and_check.py` check 2 fails | Load the full rule table in the spec's order: R-NOSHOW, R-DEPARTED, family, R-UNKNOWN. Use the spec's rule ids |
| C2 | **Blocker** | L117–128, L207–208 | m-07 (invalid JSON) is acked after a manual DLQ send, and m-08 (missing field) becomes a `MANUAL_REVIEW R-INVALIDINPUT` at WARNING. The handler spec says both **must** go in `batchItemFailures` with one ERROR line carrying `error_type` | `run_and_check.py` check 3 fails. A spec change was made silently | Follow the spec. If MANUAL_REVIEW for bad fields is wanted, raise it as a spec change first |
| C3 | High | L213 | The handler returns only `batchItemFailures`. The spec output also has `decisions: [{event_id, decision, refund_rule_id, refund_amount}]` | The decisions check cannot see any decision | Return both keys. Format `refund_amount` as a 2-dp string |
| C4 | High | L41, L173, L191, L207 | The ticket guard is taken for MANUAL_REVIEW as well as APPROVE. Nothing resolves a MANUAL_REVIEW or releases the guard. Invalid events also go "through the normal transaction", so an invalid `ticket_number` becomes part of the key `TICKET#<value>` | (a) A producer corrects a bad field and resends with a new `event_id`: the resend is rejected as `R-DUPTICKET`. (b) All events lacking a valid ticket number share or poison one key. (c) A `ticket_number` over about 2 KB breaks the key (partition key max 2,048 bytes†): `ValidationException` → classified as "any other ClientError" → retried 5× → DLQ | Take the guard on APPROVE only. Never build a key from an unvalidated value. Define who resolves a MANUAL_REVIEW if the guard stays |
| C5 | Medium | L111, L125 | `contract_version` is required (major 1) and a bad value means `R-INVALIDINPUT`. Behaviour when the attribute is **absent** is not stated, and 0/10 repo fixtures have it | A strict reading turns all 10 fixtures into MANUAL_REVIEW | State: absent = accepted as `1.0`. Test it |
| C6 | Medium | L165 | `refund_amount` is stored as a DynamoDB **number** (`Decimal("3090.00")`). DynamoDB numbers drop trailing zeros† | Reading back gives `3090`, so the spec string `"3090.00"` is wrong unless re-quantised everywhere it is read | Store money as a string, or as integer minor units. Quantise on output |
| C7 | Medium | L202–203 | On a redelivery of an APPROVE, **both** transaction reasons are `ConditionalCheckFailed` (EVENT exists and TICKET exists). The matrix does not state which wins | If the TICKET reason is read first, every redelivery logs `duplicate_ticket` and inflates `DuplicateTickets` | State and test: EVENT reason (index 0) takes precedence |
| C8 | Medium | L18–19, L4 | R3 (2,000/day) and R4 ("ordering not required") cite `m2-arch-variants-kshitij123.md`, which is not in the repo. The repo's `day2/prompts/m2-arch-variants.md` says 4,000/day and **ordering per pnr: yes** | If the repo prompt applies, SQS Standard (L82) breaks a stated requirement. I cannot tell which prompt is authoritative | Commit the cited prompt, or reconcile. Blocking question for the designer |
| C9 | Low | L199–211 vs L345 | §11 says R-DUPTICKET and R-INVALIDINPUT also emit `cancellation.decided`. The matrix lists a different single log line for each | Unclear whether they count in `RefundDecisions`, `DuplicateTickets`, or both | State the emitted lines per outcome |

---

### Security — `2/3`

**Anchors:** 3 ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged · 2 no wildcards; secrets via env; PII not addressed · 1 some wildcards · 0 `*` / hardcoded secrets

**What is good:**
- Four ARN-scoped statements with named verbs (L293–315).
- An explicit log group and role, avoiding the `*` in the default basic-execution policy (L86).
- Config from env vars. Synthetic data only. No account ids in code.
- The settlement reader can `Query` only (L283).

| # | Sev | Line | Defect | Failure mode | Fix |
|---|---|---|---|---|---|
| S1 | High | L314 | `Resource: !Sub "${RefundLogGroup.Arn}:log-stream:*"`. The CloudFormation `Arn` of a log group already ends in `:*`† | The resulting ARN does not match real log-stream ARNs, so `CreateLogStream` / `PutLogEvents` are denied†. The function still decides and writes to DynamoDB, but logs, metric filters, alarms and the dashboard stay empty. R9/R10 cannot be shown | `Resource: !GetAtt RefundLogGroup.Arn`. Verify with a deployed test log line |
| S2 | High | L284 | The settlement reader gets `cloudwatch:GetDashboard` only. Rendering the dashboard also needs `cloudwatch:GetMetricData` (no resource-level permission†) and Logs Insights actions (`logs:StartQuery`, `GetQueryResults`) | The dashboard is blank for the reader, or someone adds `Resource: "*"`, which breaks AGENTS L19 (this would pull Security to 1 unless documented as an exception) | List the real actions. Document any unavoidable `*` as a reviewed exception, or give the settlement team the GSI query only |
| S3 | Medium | L229, L283, L422–432 | No `Condition`s: no TLS-deny on the queues, no queue policy restricting who can send (the producer role is described but never created), and no trust policy for `settlement-reader` | Anyone in the account with sqs permissions can inject cancellations. It is unclear who can assume the reader role | Queue policies (`aws:SecureTransport`, producer-only send), a trust policy with conditions |
| S4 | Medium | L208, L382 | The quarantine path copies the **raw, unparseable body** to the DLQ for 14 days, readable by any principal with `sqs:ReceiveMessage`. There is no data classification | A malformed message can carry passenger data, which then sits unlogged but readable | Restrict DLQ reads to a named role; shorten retention; tag data classes; note it in the design |
| S5 | Medium | L422–432 | Two custom-named IAM roles (function role, settlement reader). Named IAM resources need `CAPABILITY_NAMED_IAM`†, and the repo's Day 1 notes (`CLAUDE.md`) say sandboxes may block `iam:CreateRole` and use an `ExistingRoleArn` fallback | The stack fails to deploy in a restricted sandbox | Add the `ExistingRoleArn` fallback and the capability flag to the deploy notes |
| S6 | Low | L317 | Open question whether `ReturnValuesOnConditionCheckFailure: ALL_OLD` needs `dynamodb:GetItem`† | A permission gap is found at test time | Settle it in the design, not in the sandbox |

---

### Observability — `2/3`

**Anchors:** 3 powertools Logger + correlation_id + EMF + classified errors · 2 JSON logs + classified errors; no metrics yet · 1 JSON logs only · 0 `print` / silent except

**What is good:**
- 10/10 generated lines pass the checker; `correlation_id` is on every line and the decision record.
- Each outcome has its own `message`, and errors are classified with `type(e).__name__`, never `str(e)` (L210).
- Metric filters instead of EMF is the correct call: EMF adds keys the contract rejects (L85).
- Anchor 3 (Powertools + EMF) is a Day 4 item and conflicts with the contract today, so 2 is the highest score reachable now.

| # | Sev | Line | Defect | Failure mode | Fix |
|---|---|---|---|---|---|
| O1 | High | L355–361, L44 | The 3 alarms have no action (Q5 deferred) | A quarantined message or a stuck backlog is visible only to someone looking at a dashboard. Decisions go missing from settlement unnoticed | SNS topic with an email parameter as the alarm action |
| O2 | Medium | L355–361 | No `TreatMissingData`. Idle queues stop publishing SQS metrics†, and a metric filter creates no data points when nothing matches | Alarms sit in INSUFFICIENT_DATA instead of OK; on a quiet day the dashboard looks broken | `TreatMissingData: notBreaching` on all three |
| O3 | Medium | L100, L448 | `service` = `accelya-m2-kshitij123-refund`. The handler spec says `accelya-m2-cancellation`. The contract pattern accepts both | Queries and filters written against the spec's value miss these lines | Use the spec value and put the learner in `learner_id` (an allowed key) |
| O4 | Medium | §11 | The design never says how log lines are emitted. Lambda's default text format with the `logging` module adds a prefix that breaks JSON metric filters† | `$.message` filters match nothing | Emit with `print(json.dumps(...))` as Day 1's `emit()` does; verify the filters on real output |
| O5 | Low | L347–353 | The Logs Insights widget shows `limit 100` rows, not "every decision" (that is the GSI query), and re-runs on each refresh | R2 is met by the GSI, not the dashboard | State that the GSI is the source of truth |
| O6 | Low | L420 | Log retention 30 days; the course norm is 7 | Logs outlive the sandbox | Parameter: 7 in the sandbox |

---

### Scalability — `2/3`

**Anchors:** 3 idempotent + bounded memory + maintainable + tested at 10× · 2 idempotent + bounded; maintainability OK · 1 idempotent only · 0 unbounded / non-idempotent / over-abstracted

**What is good:**
- Idempotent at both levels, one plain Lambda, batch ≤ 10, `MaximumConcurrency` 5 (valid; the minimum is 2†).
- Visibility timeout sized from the function timeout. A failure-scenario table (L474–487).
- At 10× (about 8 events/s) every limit in the design is comfortably clear.

| # | Sev | Line | Defect | Failure mode | Fix |
|---|---|---|---|---|---|
| Sc1 | High | L217–219 | SDK timeouts are connect 2 s + read 5 s with 3 attempts, so one call can take about 21 s. The batch runs 10 records in sequence under a 30 s Lambda timeout. "~50 ms per record" is the happy path only | Under DynamoDB degradation one slow batch exceeds 30 s, the **whole batch** is retried (partial responses apply only when the function returns), and receive counts go up for every record, including ones already written. After 5 receives, healthy records reach the DLQ and the alarm fires | Check `context.get_remaining_time_in_millis()` before each record and return the unprocessed ones as `batchItemFailures`. Lower the SDK attempts or read timeout |
| Sc2 | Medium | L389 | Visibility timeout 180 s = exactly 6 × the timeout. AWS guidance is 6 × timeout **plus** `MaximumBatchingWindowInSeconds`†, here 185 s | A record may become visible again while its batch is still running | Set 190–200 s |
| Sc3 | Medium | L181 | "One `Query`" for a day. A Query returns at most 1 MB per page†; a day of 2,000–6,000 records at about 0.6–1 KB is 2–6 pages | The settlement user sees only the first page | Document `LastEvaluatedKey` pagination |
| Sc4 | Medium | L401 | `DeletionProtectionEnabled: true` is hard-coded | The course's end-of-day `sam delete` / cleanup fails on the table, leaving orphan resources | A parameter, off in the sandbox |
| Sc5 | Medium | §16 | No load test. Tests 1–9 are functional; the 10× claim in §15 is cost arithmetic only | Anchor 3 cannot be awarded | Add: about 500 events/min for 10 min, plus a DynamoDB-slowdown test for Sc1 |
| Sc6 | Low | L180–182 | The GSI key is one value per day, so all writes of a day share one GSI partition key. The claim "no hot key" is overstated; a single key sustains about 1,000 WCU/s† | Fine at 10×. A ceiling exists at much higher volume, and a throttled GSI back-pressures base-table writes | Say so, and name the scale at which the key must be sharded |
| Sc7 | Low | none | No TTL or retention; the table grows without bound (about 0.15 GB/month at this volume) | Immaterial now | State a retention decision |

---

### Cost — `2/3`

**Anchors:** 3 workload-appropriate service + sampled where applicable + cost-per-record measurable · 2 workload-appropriate service; no sampling discipline · 1 workload-appropriate; cost not considered · 0 wrong service

**What is good:**
- Right services for 60k events/month: SQS Standard, one Lambda, on-demand DynamoDB; Kinesis, Aurora and SNS were rejected or removed.
- I re-added §15: 0.31 + 0.01 + 0.08 + 0.19 + 0.07 + 0.04 + 1.50 + 0.30 + 3.00 = **$5.50**.
- The ~650k empty SQS receives, the 2× transactional WRU and the fixed vs variable split are all modelled.
- The text admits the DynamoDB price depends on the Nov 2024 reduction, and asks for a calculator check.

| # | Sev | Line | Defect | Fix |
|---|---|---|---|---|
| Co1 | Medium | §15 | No cost-per-event figure or metric. It can be derived (≈ $0.00009/event), but nothing measures it | Report cost per 1,000 events and how it will be tracked |
| Co2 | Low | L545, L547 | Free tier ignored (10 custom metrics, 10 alarms, 3 dashboards†), and the dashboard is "$3 (free if…)". The total is an upper bound, which is not said | Give both numbers |
| Co3 | Low | L347–353 | The Logs Insights widget bills per GB scanned on every refresh†. Negligible, but missing from the model | Add one line |
| Co4 | Low | §11 | 3 INFO lines per event, with no DEBUG-off or sampling rule | State the rule for high-volume runs |

---

## Service limits check

| Service | Limit or behaviour (†) | Design | Verdict |
|---|---|---|---|
| SQS Standard | At-least-once, best-effort order | R4 assumes order is not needed | **Depends on C8**; ok only if the prompt really says so |
| SQS + Lambda ESM | Visibility ≥ 6 × timeout + batching window | 180 s (6 × 30) with a 5 s window | **Short by 5 s** (Sc2) |
| SQS + Lambda ESM | `MaximumConcurrency` ≥ 2 | 5 | Ok |
| SQS DLQ | Retention counts from the original enqueue time | 14 days, source 4 days | Ok; effective DLQ time is shorter by the time spent in the source |
| SQS metrics | Not published for idle queues | Alarms with no missing-data setting | **Gap** (O2) |
| Lambda | A timeout fails the whole batch | 30 s vs a worst case about 200 s | **Gap** (Sc1) |
| DynamoDB `TransactWriteItems` | ≤ 100 items, 4 MB; each write costs 2× | 2 items, costed as 2× | Ok |
| DynamoDB keys | Partition key ≤ 2,048 bytes | Key built from unvalidated `ticket_number` | **Gap** (C4) |
| DynamoDB numbers | Trailing zeros dropped | Money stored as a number | **Gap** (C6) |
| DynamoDB Query | 1 MB per page; GSI reads are eventually consistent | "One Query" per day | **Gap** (Sc3). Eventual consistency is acceptable for a 5-minute target |
| DynamoDB GSI | One key per day, about 1,000 WCU/s per key | About 8 events/s at 10× | Ok at this scale (Sc6) |
| DynamoDB deletion protection | Blocks table deletion, so a stack delete fails | Hard-coded on | **Gap** (Sc4) |
| CloudWatch Logs | The `Arn` of a log group ends in `:*` | `:log-stream:*` appended | **Likely broken** (S1) |
| CloudWatch metric filters | Evaluate only new events; need JSON-valid lines; a metric exists only after a match | JSON filters with a `decision` dimension | Ok, if log lines are emitted correctly (O4) |
| CloudWatch dashboard | Widgets need data permissions beyond `GetDashboard` | Reader gets `GetDashboard` only | **Gap** (S2) |
| IAM / CloudFormation | Named roles need `CAPABILITY_NAMED_IAM`; sandboxes may block role creation | Two named roles, no fallback | **Gap** (S5) |

---

## If REVISE: what to change

1. **Correctness (C1):** implement all 6 rules from `refund_rules.json`, in the spec's order, with the spec's ids (`R-UNKNOWN`, not `R-NORULE`).
2. **Correctness (C2, C3):** follow the handler spec: m-07 and m-08 in `batchItemFailures` with one ERROR line each, and return `decisions`.
3. **Correctness (C4–C7):** guard on APPROVE only; never build a key from an unvalidated value; money as a string or minor units; EVENT reason takes precedence; absent `contract_version` is accepted.
4. **Correctness (C8):** resolve the volume and ordering requirements against the repo prompt, or commit the prompt cited.
5. **Security (S1, S2):** fix the log ARN, and list the real dashboard actions with any `*` documented as an exception.
6. **Security (S3–S5):** queue policies, TLS deny, reader trust policy, restricted DLQ reads, an `ExistingRoleArn` fallback.
7. **Observability (O1–O4):** SNS alarm actions, `TreatMissingData`, the spec's `service` value, and how lines are emitted.
8. **Scalability (Sc1, Sc2, Sc4, Sc5):** time budget per record, visibility 190–200 s, deletion protection as a parameter, and a load test.
9. **Cost (Co1):** cost per 1,000 events and how to track it.

**Expected result:** after items 1–4 Correctness can reach 2–3. The total reaches **12/15** only if at least two dimensions rise to 3 (Correctness with tested edge cases, Security with Conditions and PII tagging, Scalability with the 10× test, or Cost with a per-record measurement). Observability stays at 2 until Day 4.

**Next iteration prompt addition:**
> Implement every rule in `day2/data/refund_rules.json` in its stated order, with its exact rule ids. Follow the error and output contract in the `day2/src/cancellation/handler.py` docstring exactly: invalid or missing-field records go to `batchItemFailures` with one ERROR line carrying `error_type`, and the handler returns both `batchItemFailures` and `decisions`. Take the ticket guard for APPROVE only and never build a DynamoDB key from an unvalidated value. Store money as a 2-dp string. Use `service = "accelya-m2-cancellation"`. Give every alarm an SNS action and `TreatMissingData: notBreaching`. Budget each batch against `context.get_remaining_time_in_millis()`.

---

## To verify against AWS documentation (all † items)
1. `AWS::Logs::LogGroup` `Arn` ends in `:*`, and which resource ARN `CreateLogStream` / `PutLogEvents` need.
2. Whether `cloudwatch:GetMetricData` supports resource-level permissions, and the full set of actions a dashboard viewer needs.
3. The SQS visibility-timeout guidance (6 × timeout + batching window).
4. DynamoDB: partition key 2,048 bytes; number trailing zeros; Query 1 MB page; per-partition 1,000 WCU/s; `ReturnValuesOnConditionCheckFailure` permissions.
5. Whether SQS publishes metrics for idle queues, and the reporting interval.
6. Lambda ESM `MaximumConcurrency` minimum and batch-timeout behaviour.
7. `CAPABILITY_NAMED_IAM` for named roles, and the sandbox policy on `iam:CreateRole`.
8. Current prices (SQS, DynamoDB, CloudWatch metrics, alarms, dashboards, Logs Insights) and the free-tier amounts.

---

*Pass bar: ≥12/15 AND every dim ≥2.*
