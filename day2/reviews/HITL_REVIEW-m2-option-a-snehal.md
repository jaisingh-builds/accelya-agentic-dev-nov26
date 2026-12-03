# HITL_REVIEW — m2-option-a (Snehal)

---

**Artefact:** `m2-option-a-final-architecture-Snehal.md` and author pre-review `HITL_REVIEW-m2-option-a.md`
(code artefacts named there — `day2/template.yaml`, `handler.py`, `redrive_dlq.py`, `test_handler.py` — were not available to this reviewer; this review covers the design and the pre-review)
**Author:** Snehal
**Reviewer:** `suhita` (peer review)
**Date:** 2026-11-25
**Module:** `M2`
**Lab:** `lab-3`

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                 |
|----------------|-------|---------------------------------------------------------------------------------------------|
| Correctness    | 2     | Fixtures 6/6 and 4 unit tests pass (author); but ordering key is `ticket_number`, not `pnr`, and the DLQ drain loses valid events |
| Security       | 2     | No wildcards, named actions on ARNs; public REST endpoint, raw PII in queue + DLQ, settlement role trusts account root |
| Observability  | 2     | Contract-conformant JSON logs, classified errors, alarms; correlation_id not stored on the decision record; alarms have no actions |
| Scalability    | 2     | Idempotent conditional put, bounded batch of 10; receive-count drain dead-letters healthy messages; not tested at 10× |
| Cost           | 2     | Workload-appropriate services with a cost estimate and drivers named; estimate unverified, cost per record not measured |
| **TOTAL**      | 10/15 |                                                                                             |

**Logging contract (from Day 2, mandatory):** author reports `run_and_check.py` check 4 → 11 records, CONFORMANT (0 violations). Not verified on deployed CloudWatch output.

**Verdict:** **REVISE** (10/15, below 12)

---

## Findings

| # | Severity | Where (architecture file) | Finding | Failure mode | Fix |
|---|---|---|---|---|---|
| 1 | High | L24, L38, L85 | Same-group deferral + `maxReceiveCount 3`. Deferred messages are received and returned too, so their receive count rises with the failed one | One poison message sends every later message of that ticket to the DLQ after 3 cycles — valid refunds dead-lettered, then redriven out of order (L90) | Raise `maxReceiveCount` (e.g. 10) and alarm on `ApproximateReceiveCount`; on the poison message's last receive, hold its group instead of failing it; add a test for this path |
| 2 | High | L12, L41 | Ordering by `MessageGroupId = ticket_number` | Requirement is per PNR; a re-booking creates a new ticket, so it lands in a different group and can be decided before its cancellation | `MessageGroupId = pnr`; table PK `pnr`, SK `event_id`; or record the requirement change with sign-off |
| 3 | High | L50, L109 | API model lets extra fields pass through | `passenger_name` and `contact_email` stored in the queue and DLQ for up to 14 days | Request mapping that forwards only the required fields |
| 4 | Medium | L20, L37 | Public REST API endpoint (SigV4) for a producer that could send to SQS directly | Extra attack surface, extra cost, extra untested VTL mapping | Let the producer call `sqs:SendMessage` with its own role, or keep the API and justify it |
| 5 | Medium | L57, L81 | correlation_id not stored on the decision record; settlement hop "selects by event_id" | A decision can't be traced back to its request from the settlement side | Store `correlation_id` on the record |
| 6 | Medium | L85–86 | Other tickets' messages in the batch keep processing after a failure | Deviates from the course handler spec and AWS FIFO guidance (stop at first failure, return every later messageId) | Follow the spec, or document and test the deviation |
| 7 | Low | L113 | Settlement read role trusts the account root | Any principal in the account allowed by its own policy can read decisions | Trust a named role only |
| 8 | Low | L114 | Alarms have no action target | Nobody is notified when the DLQ fills | Add an SNS topic action |
| 9 | Low | L115 vs L41 | Risk 7 says "add a GSI only if the business asks" but the design already has GSI `airline-settlement-date` | Self-contradiction | Remove or reword risk 7 |

## Pre-review corrections

| Item | Author | Reviewer | Why |
|---|---|---|---|
| Cost score | 1 | 2 | Anchor 1 = "cost not considered"; the design gives an estimate and names the drivers, which is anchor 2 |
| Correctness | 2 | 2 (kept) | Tests pass, but findings 1 and 2 must be fixed before PASS |
| Defect 15 (PII persisted) | "Partly fixed" | Open | PII still persisted in the queue and DLQ (finding 3) |

---

## Per-dimension detail

### Correctness — `2/3`
- Matches the handler spec on the 10 fixtures, including m-07/m-08 failures and minted correlation_id for m-10 (author evidence).
- Rules, Decimal `ROUND_HALF_UP`, string money and duplicate-as-success are right.
- Findings 1 and 2: the DLQ drain loses valid events, and the ordering key misses the per-PNR requirement.
- DynamoDB error paths and the API VTL mapping are untested (author's own open item).

### Security — `2/3`
- Explicit roles, named actions on ARNs, no `*`; API role limited to one queue with `aws:SourceAccount`.
- API logging off, data trace off — no payload in API logs.
- Findings 3, 4 and 7 keep it below 3.

### Observability — `2/3`
- One JSON line per record with `message_id`, `correlation_id`, `boundary`; ERROR lines carry `error_type` and `error_code`; contract check CONFORMANT locally.
- Findings 5 and 8; no Powertools or EMF metrics yet.

### Scalability — `2/3`
- Conditional put makes redelivery idempotent; batch 10, 256 MB; FIFO throughput well above the 50/min peak.
- Finding 1 (drain) and order loss on redrive; no 10× test.

### Cost — `2/3`
- API Gateway, SQS FIFO, one Lambda and on-demand DynamoDB suit 2,000/day; ~$0.40–0.80/month estimated with drivers named.
- Not 3: estimate unverified, cost per record not measured, API Gateway adds cost that may not be needed (finding 4).

---

## If REVISE: what to change

1. **Correctness** — Fix the DLQ drain (finding 1) and change the group key to `pnr` (finding 2); add tests for both and for the DynamoDB error paths.
2. **Security** — Strip PII before SQS (finding 3); narrow the settlement role trust (finding 7); justify or remove the API (finding 4).
3. **Observability** — Store `correlation_id` on the decision record; add alarm actions.
4. **Cost** — Measure cost per record after a deployed run.

**Next iteration prompt addition:**
`Group FIFO messages by pnr. Do not let deferred messages exhaust maxReceiveCount - hold the group instead. Forward only required fields to SQS (no passenger_name or contact_email). Store correlation_id on the decision record. Add tests for the DLQ-drain path, ConditionalCheckFailedException and throttling.`

---

*Pass bar: ≥12/15 AND every dim ≥2.*
