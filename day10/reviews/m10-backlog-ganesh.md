# M10 Backlog — ganesh

**Branch:** day10-ganesh
**Run ID:** ganesh-d10-001

---

## Scope limits stated at presentation (required)

| Scope limit | Current state | Next step |
|-------------|--------------|-----------|
| Booking is SEEDED | Reference data from `day8/src/decider/ref/bookings.json` | Item 1 below |
| Settlement is PROJECTED | fare_amount − approved_refund (Athena SQL) | Item 2 below |

---

## Backlog items (ordered by production impact)

### 1. Booking events on a queue (SEEDED → LIVE)

**Current:** `capstone_flow.py` reads `bookings.json` and builds a CSV directly.
No booking event arrives on a queue.

**What production needs:**
- A `booking-event.v1.json` schema arriving on SQS (or EventBridge) from a reservation platform
- `capstone_flow.py` step 1 replaced with an SQS consumer that receives and validates the booking event
- The ticket-issue CSV is derived from the booking event, not from a local JSON file

**Effort:** Medium — Day 6/7 pattern already exists; needs new schema + consumer Lambda

---

### 2. Remittance matching (PROJECTED → ACTUAL)

**Current:** SQL 14 computes `fare_amount − approved_refund` as the settlement.
No BSP/IATA remittance file is loaded.

**What production needs:**
- A BSP remittance file (IATA BSPLink format) landed in S3 on settlement date
- A new Athena table over `remittances/` prefix
- SQL 14 extended to JOIN `curated_tickets` → `decisions` → `remittances` on `ticket_number` + `settlement_date`
- Discrepancy report: rows where projected ≠ actual (over-collection or under-payment)

**Effort:** Medium-High — new S3 prefix, Glue crawler or SAM Athena table, SQL update

---

### 3. MANUAL_REVIEW SLA monitoring

**Current:** `15_open_reviews.sql` lists open MANUAL_REVIEW items but there is no alert if they age past an SLA threshold.

**What production needs:**
- A CloudWatch alarm on the `manual_review_pending_count` metric (emitted by the decider's EMF block)
- Threshold: > 0 for more than 4 hours → SNS alert to the OPS inbox
- Runbook: `day9/runbooks/manual-review-sla.md`

**Effort:** Low — alarm + runbook, Day 9 pattern

---

### 4. DLQ replay automation

**Current:** `replay.py` manually re-sends from the S3 archive.
If the DLQ has messages, an operator must re-drive them manually.

**What production needs:**
- A Lambda triggered by the DLQ with `MaxReceiveCount = 1`
- On first message: logs `event.dead_lettering` (already in the decider), creates a CloudWatch alarm
- Operator-initiated re-drive via `aws sqs start-message-move-task` (not automatic — deliberate human gate)

**Effort:** Low — Day 7/9 pattern

---

### 5. Multi-airline, multi-currency settlement

**Current:** Only Air India (AI, INR) tickets are tested.
`14_settlement_total.sql` groups by currency but only INR rows exist.

**What production needs:**
- United Airlines (UA, USD) tickets in the same run to exercise multi-currency totals
- Currency conversion table in Athena for cross-currency settlement reporting
- Day 4 validation rules for UA ticket prefix (prefix `016`)

**Effort:** Low for data, Medium for conversion table

---

### 6. Take-home readiness check (due Sun 6 Dec)

Apply the 12-row readiness scorecard to the architecture in `day10/takehome/ARCHITECTURE.md`.

```bash
cp day10/reviews/m10-readiness-review.template.md \
   day10/takehome/readiness-ganesh.md
# Score each row, then:
git add day10/takehome/readiness-ganesh.md
git commit -m "m10 take-home: ganesh"
git push
```

---

*Items 1 and 2 are the scope limits stated at the presentation. Items 3–5 came from the peer review and trainer critique.*
