# Critical review — m2-arch-variants_gg-trainer.md

**Artefact:** `day2/outputs/m2-arch-variants_gg-trainer.md` (3 options, Claude Sonnet 4.5, from `day2/prompts/m2-arch-variants_GG.md`)
**Checked against:** the technical prompt, `AGENTS.md`, `docs/LOGGING_CONTRACT.md`, `docs/service-boundary-6q.md`
**Date:** 2026-11-25 · **Status:** draft prepared with Claude; a human reviewer confirms before it counts.

**Verdict: none of the three options is ready to build.** Option 1, which the model recommends, fails the
prompt's ordering requirement. Option 3 is the only one that meets ordering, but two of its hops use
EventBridge Pipes in ways AWS doesn't support. No option implements the refund rules the prompt adds, prevents a
double refund, or addresses authentication, encryption or the logging contract.

---

## 1. Requirement coverage (prompt → options)

| Prompt requirement | Opt 1 | Opt 2 | Opt 3 | Finding |
|---|---|---|---|---|
| Decision APPROVE / REJECT / MANUAL_REVIEW | Partly | Partly | Partly | Engines are named, but no option says where each outcome comes from. |
| Settlement sees **every** decision | ✗ | ✗ | ✓ | Opt 1 SQS send "retry 3x, then continue" drops decisions silently. Opt 2's DynamoDB→SNS hop doesn't exist (see 2.2). |
| Ordering "as per ticket" | ✗ | ✗ | ✓ | Opt 1 keys DynamoDB on `event_id`, so stream order is per event, not per ticket; EventBridge is unordered. The table's "best-effort per pnr" isn't backed by the design. |
| 2,000/day, 50/min peak | ✓ | ✓ | ✓ | Every option handles it easily; ~1 event/second is tiny. The "hot partition" and "FIFO bottleneck" risks are not real at this load. |
| Refund less than original fare | ✗ | ✗ | ✗ | Not mentioned anywhere. |
| Cancelled ticket must not be utilised | ✗ | ✗ | ✗ | Needs a coupon-status lookup against the original issued ticket; no option has a source for the original ticket. |
| < 2 days to utilisation → 50 % fare + full taxes | ✗ | ✗ | ✗ | Only Opt 2 mentions `utilisation_date` as a payload field; no option implements the rule. |
| Same-day → taxes only | ✗ | ✗ | ✗ | Not mentioned. |
| No Kinesis / MSK / EC2 | ✓ | ✓ | ✓ | Respected. |
| Never log names, emails, fare amounts | ✗ | ✗ | ✗ | No option states a logging rule; Opt 1's failure path "logs to CloudWatch" invites logging the payload. |
| Justify the cost | Wrong | Wrong | ≈ | Figures are inflated ~100×; see "Reviewer cost check" in the artefact. |

## 2. Technical gaps and errors

### 2.1 Option 1 — EventBridge → Lambda → DynamoDB → Streams → Lambda → SQS → Lambda → S3
- **No per-ticket ordering.** Partition key `event_id` means two cancellations of the same `ticket_number` are
  independent items, processed in any order and possibly in parallel.
- **Double refund possible.** Nothing stops two events for one `ticket_number` both being APPROVED. Needs a
  conditional write keyed on `ticket_number`, e.g. `attribute_not_exists` or a status check.
- **Silent loss.**
  - Validator: "catches, logs to CloudWatch" drops the event.
  - Engine → SQS: "retry 3x, then continue" drops the decision.
  - Both break "settlement sees every decision".
- **Meaningless failure path.** "Transaction rollback" on a single `UpdateItem` means nothing.
- **Wrong count.** The comparison table says "5 Lambdas", but the design has 3.
- **Mixed-up retry semantics.** "DLQ after 2 retries" is Lambda's async retry. EventBridge has its own target
  retry policy (default 24 h / 185 attempts) and DLQ, and neither is set.

### 2.2 Option 2 — API Gateway → Step Functions → Lambdas → DynamoDB → SNS → Lambdas
- **Hop that doesn't exist.** DynamoDB → SNS can't happen directly. The role is named `LambdaPublishSNS`,
  but no Lambda appears in that hop. Something has to publish: Streams + Lambda, or Pipes.
- **Sync call needs Express, but cost uses Standard.** API Gateway can only wait synchronously on an Express
  workflow (`StartSyncExecution`), yet the cost uses Standard pricing ($25/M transitions). The design must pick one.
- **Unsafe default.** "Catch state, default REJECT" means a system error automatically refuses a refund. A
  failure must go to MANUAL_REVIEW or be retried, never to a business REJECT.
- **Garbled limits.**
  - "25K execution history limit; archive after 90 days" mixes up the 25,000-events-per-execution limit with
    the 90-day retention.
  - "1K concurrent executions" isn't a real Step Functions limit.
- **No ordering.** Parallel executions per ticket can race.

### 2.3 Option 3 — SQS FIFO → Lambda → Aurora Serverless → EventBridge Pipes → S3 → Athena
- **Two hops AWS doesn't support.**
  - **Aurora → EventBridge Pipes (CDC):** Pipes can't read from Aurora or RDS. Its sources are SQS, Kinesis,
    DynamoDB Streams, Amazon MQ, MSK and self-managed Kafka.
  - **Pipes → S3 (Parquet):** S3 isn't a Pipes target. It would need Firehose, which also converts to Parquet.
- **Wrong FIFO limit.** The limit is per queue (300 API calls/s, 3,000 msgs/s with batching, far higher in
  high-throughput mode), not "300 TPS per MessageGroupId". At ~1 event/s it doesn't matter.
- **Wrong cold-start claim.** Aurora Serverless v2 with a 0.5 ACU minimum has no "30 s cold start". Only
  auto-pause (scale to 0) has a resume delay.
- **Correlation ID confused with ordering key.** `ticket_number` as MessageGroupId is the ordering key, not a
  correlation ID.
- **Good parts to keep:** FIFO with MessageGroupId = `ticket_number` gives per-ticket ordering, and FIFO
  deduplication (dedup ID = `event_id`) gives exactly-once handling within 5 minutes.

### 2.4 Across all options
- **Six questions answered only shallowly.**
  - **Payload:** no versioning or contract.
  - **Timeouts:** none stated.
  - **Retry counts:** mostly unstated.
  - **Correlation ID:** none takes it from a message attribute and carries it on every hop, as the logging
    contract requires (`event_id`, `execution_id` and MessageGroupId are used instead).
- **No source for the original ticket.** No option reads the original issued ticket: original fare, taxes, coupon
  status and utilisation. So "refund less than original fare" and "not utilised" can't be checked.
- **No idempotency design** for redelivery (SQS, Streams and EventBridge are all at-least-once).
- **No naming.** The `accelya-m2-<learner>-` resource prefix isn't used, and no resources are named.
- **Wrong prices.** DynamoDB on-demand is quoted at the pre-Nov-2024 rate ($1.25/M writes; now about $0.625/M).

## 3. Security review

| # | Finding | Opt | Severity |
|---|---|---|---|
| S1 | **Unauthenticated refund API.** API Gateway has no authoriser (IAM, Cognito or Lambda), no WAF, no throttling or usage plan. Anyone who finds the URL can submit cancellations, a direct fraud path. | 2 | High |
| S2 | **Double refund / replay.** No idempotency on `ticket_number`; a replayed or duplicate event pays twice. | 1, 2 | High |
| S3 | **IAM not scoped.** Only role names like `LambdaWriteDynamoDB`; no actions, no resource ARNs, no Conditions. AGENTS.md requires named actions on ARN-scoped resources. | All | Medium |
| S4 | **Invoke permissions modelled as roles.** EventBridge, SNS and S3 invoke Lambda through the function's resource policy, which needs `aws:SourceArn` / `aws:SourceAccount` against confused-deputy attacks; none is stated. | 1, 2 | Medium |
| S5 | **PII spread.** "Full cancellation event JSON" is stored and streamed (`NEW_IMAGE with all attributes`). Real events carry `passenger_name` and `contact_email`, which then flow through DynamoDB Streams and onward. Strip PII at the first hop. | 1 | Medium |
| S6 | **No encryption at rest stated.** No KMS for DynamoDB, SQS, SNS, S3 or Aurora; no TLS-only bucket policy. | All | Medium |
| S7 | **S3 public access not addressed.** Audit CSV/Parquet buckets need Block Public Access (AGENTS.md: no public buckets) and versioning or Object Lock for audit. | 1, 3 | Medium |
| S8 | **Database credentials and network.** Aurora via the Data API needs a Secrets Manager secret plus scoped `rds-data:ExecuteStatement` and `secretsmanager:GetSecretValue`; the VPC isn't designed. | 3 | Medium |
| S9 | **Logging contract absent.** No statement that logs carry identifiers only. "Logs to CloudWatch" on failure risks logging fare amounts and PII (a stated non-goal). | All | Medium |
| S10 | **Reporting access.** Athena over refund data needs workgroup limits and table-level access (Lake Formation or bucket policy). | 3 | Low |

**Artefact scan (the file itself):** no account IDs, access keys, secrets or emails, and no ARNs. The only
customer-like values are the synthetic PNR `LM4K8D` and fare `4120.00` in the prompt's example, from the
course fixtures. **Clean.**

## 4. Gaps in the prompt itself (fix these before re-running)
1. **No tax field.** "Refund full taxes" is asked for, but the event has no `tax_amount`.
2. **Contradiction.** "Refund fare should be less than original fare" conflicts with FLEX/BUSINESS refunding
   100 %. It should say "not more than".
3. **No rule precedence.** The new utilisation rules (50 % / taxes-only) don't say where they fall in
   `refund_rules.json` order (before or after R-NOSHOW, R-DEPARTED, the fare families).
4. **Undefined date.** `utilisation_date` isn't defined (travel date? coupon-use date?), and the event has no
   cancellation date to compare it with.
5. **Vague requirements.** "Ordering: as per ticket" and "settlement must see every decision" need concrete
   form: what happens to a second cancellation of the same ticket, and how settlement sees decisions (queue,
   table, file?).
6. **No source for the original ticket.** Name where the original issued ticket comes from.
7. **Typos.** `orinal`, `afre`, and a stray `>` after "flight disruption".

## 5. Recommendation
Build a corrected Option 3 with DynamoDB in place of Aurora, Pipes and Athena:
- **Intake:** SQS FIFO, with MessageGroupId = `ticket_number` and dedup ID = `event_id`.
- **Decision Lambda:**
  - read the original ticket;
  - apply the rules with Decimal, ROUND_HALF_UP;
  - conditional-write the decision, keyed on `ticket_number`;
  - partial batch failures go to the DLQ.
- **Settlement:** DynamoDB Streams → settlement Lambda or SQS, giving settlement every decision.

It meets ordering, idempotency and "every decision", stays under the 10-Lambda limit with 2 functions, and costs
under $1/month at this volume.

---

## 6. Re-run with the fixed prompt (v3) — 2026-11-25

Prompt rewritten: rules moved into a RULES section; tax_amount, cancellation_date, utilisation_date and the
original-ticket store defined; caps clarified; MUST section added for idempotency, failure paths, security,
logging and naming; costs required line by line. Earlier outputs are kept as `.v1.md` and `.v2.md`. The
answer hit the 3,500-token limit and stops at the comparison table, so it has **no comparison and no
recommendation**.

### What the fixes achieved
| Earlier gap | v3 |
|---|---|
| Hops AWS doesn't support (Pipes ↔ Aurora/S3, DynamoDB → SNS) | Fixed: every hop is a real integration (Streams → Pipes → SQS is supported) |
| No idempotency / double refund | Mostly fixed: conditional write on `ticket_number` in all three, but see the Option 1 bug |
| Error defaults to REJECT | Fixed: Option 2 catches to MANUAL_REVIEW; the others retry / DLQ |
| correlation_id not carried | Mostly fixed: taken from the SQS attribute or minted, carried as a stored attribute |
| Cost inflated ~100× | Fixed: $0.57 / $0.70 / $0.90 per month, line by line (DynamoDB still uses the old $1.25/M write price) |
| Resource naming | Fixed: `accelya-m2-<learner>-` used throughout |
| IAM without ARNs | Partly fixed: named actions on named resources; `aws:SourceArn` in Options 2 and 3 |

### Gaps that remain
1. **Per-ticket ordering: still not met by any option.** All intake is a standard SQS queue or API Gateway.
   Option 3's FIFO queue orders only settlement delivery, after the decision is made. The fix is SQS FIFO
   intake with MessageGroupId = `ticket_number`.
2. **Option 1 double-refund bug.** The decisions table key is PK `ticket_number` + SK `event_id`, with
   `attribute_not_exists(ticket_number)`. That condition checks only the item with the same PK + SK, so a
   second cancellation with a new `event_id` writes a second decision. The PK must be `ticket_number` alone.
3. **Coupon state never updated.** No option sets the original ticket to REFUNDED. Use `TransactWriteItems`
   (decision put + coupon_status condition/update) so the decision and the coupon state change together.
4. **Option 3 can lose decisions (dual write).** The decision is written, then `SendMessage` fails → 500.
   The client's retry gets the cached decision, so the settlement message is never sent. Option 1's
   Streams-based design avoids this; Option 3 needs the same.
5. **Option 2 settlement gaps.**
   - The hourly batch can lose an hour of decisions (the model says so itself).
   - "Execution idempotency token = event_id" doesn't exist for Express workflows; only Standard workflows
     deduplicate by execution name.
6. **Security MUSTs mostly ignored.**
   - Option 3's API has no authoriser.
   - No option states KMS encryption, S3 Block Public Access (Option 2's settlement bucket) or that PII is
     dropped at hop 1 (Option 1 hop 1 forwards "fields").
   - No logging rule is stated.
7. **Smaller errors.**
   - Option 3 still repeats "300 TPS per MessageGroupId"; the limit is per queue.
   - Pipes' SQS target sets MessageGroupId and dedup ID, not message attributes, so correlation_id must
     travel in the body.

### Verdict
Much closer, but still **REVISE**. The best base is **Option 1** with four changes:
1. SQS FIFO intake, MessageGroupId = `ticket_number`, dedup ID = `event_id`.
2. Decisions PK = `ticket_number` only.
3. `TransactWriteItems` for decision + coupon_status.
4. correlation_id in the Pipes message body.

Then it meets ordering, idempotency and "settlement sees every decision" for under $1/month, with 2 Lambdas.
The Day 2 Bedrock budget is used up (3/3), so any further run needs `--force` and counts against the course
total of 20,000 tokens.
