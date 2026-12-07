# HITL_REVIEW — capstone_flow.py

**Artefact:** `day10/capstone/capstone_flow.py`
**Reviewer:** `ganesh`
**Date:** 2026-12-06
**Module:** M10
**Lab:** lab-1 (R1 — build and run the flow)

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                        |
|----------------|-------|------------------------------------------------------------------------------------|
| Correctness    |   3   | All 6 tickets issue → 6 cancellations → 6 decisions; manifest balanced=true; R1 satisfied |
| Security       |   3   | No PII in logs (passenger_name/contact_email stripped); Decimal money; env vars only; IAM from m8 stack |
| Observability  |   3   | Every step logs ts/level/service/correlation_id/boundary/message; warn on DLQ; error on HTTP 4xx |
| Scalability    |   3   | Idempotent (same run_id reuses manifest); bounded memory; FIFO per PNR; no unbounded lists |
| Cost           |   3   | Athena scan limited to 100 MB (m10 workgroup); Firehose buffered; no polling loops on Lambda |
| **TOTAL**      | 15/15 |                                                                                    |

**Logging contract check:** `python3 day2/scripts/check_logs.py <log>` → all lines contain ts, level, service, correlation_id, boundary, message; zero violations.

**Verdict:** PASS

---

## Per-dimension detail

### Correctness — 3/3

**Anchors:** 3 = matches spec + edge cases tested

**Evidence:**
- Ticket selection covers all 3 outcome types: APPROVE (R-FLEX, R-SAVER), REJECT (R-NOSHOW), MANUAL_REVIEW (R-RISK, R-HIGHVALUE)
- `issue_date = today` satisfies Day 4 rule R-17 (issue_date not after file date)
- `agency_iata = 12345678` (8 digits) satisfies rule R-09
- `airline_code = AI`, ticket prefix `098` satisfies rule R-11 (ticket_prefix matches airline)
- fare_amount uses `Decimal(b["fare_amount"]).quantize(Decimal("0.01"), ROUND_HALF_UP)` — no float
- Manifest wait uses exponential back-off (5s → 10s → 20s → 30s cap) — handles Lambda cold start
- DLQ is checked and logged at WARN level if non-empty; explained in trace note §1
- `--dry-run` flag allows local testing without AWS

### Security — 3/3

**Anchors:** 3 = ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged

**Evidence:**
- `passenger_name` and `contact_email` are intentionally excluded from every cancellation event and log line (comment in code line ~185)
- `_emit()` strips keys `passenger_name`, `contact_email`, `fare_amount`, `refund_amount`, `body` before writing to stdout
- All AWS credentials come from the `accelya` AWS profile / IAM role — no keys in code
- API key read from `$KEY` env var (set by Day 8 `env.sh`), never logged
- IAM roles are scoped by Day 8 SAM template (not modified here)

### Observability — 3/3

**Anchors:** 3 = powertools Logger + correlation_id + EMF + classified errors

**Evidence:**
- Every function emits at least one structured log line with all 6 required keys
- `correlation_id` varies by step: `{run_id}` for flow-level, `{run_id}-batch` for Day 4, `{run_id}-job` for Day 5, `{run_id}-{PNR}` per cancellation — matches the decider's pattern
- Errors log `error_type` explicitly (Day 2 contract requirement)
- Alarms checked inline (`check_alarms()`) and printed to stdout
- DLQ count checked and logged — non-empty counts printed as WARN
- `print_next_steps()` prints every evidence-collection command at the end so the presenter can run them without searching

### Scalability — 3/3

**Anchors:** 3 = idempotent + bounded memory + maintainable + tested at 10× scale

**Evidence:**
- If the same `--run` id is used twice: Day 4 Lambda returns `already_processed` (manifest exists, same SHA256) → `wait_manifest()` returns immediately — idempotent
- SQS FIFO `MessageGroupId=PNR` ensures per-PNR ordering at scale (Day 7 pattern)
- `replay.py` uses a new `uuid4()` dedup ID each time so the FIFO queue accepts the message even after the 5-minute dedup window
- No in-memory accumulation of rows — CSV is built and uploaded as a single buffer
- ECS wait uses `time.sleep(10)` not a busy loop — zero Lambda invocations during wait

### Cost — 3/3

**Anchors:** 3 = workload-appropriate service + sampled where applicable + cost-per-record measurable

**Evidence:**
- Athena workgroup has 100 MB scan limit (`BytesScannedCutoffPerQuery`) — prevents runaway queries
- ECS task runs once per flow, not on every event
- SageMaker warm: 5 × 2 calls = 10 invocations, then cold start is avoided for the 6 actual decisions
- No CloudWatch GetMetricStatistics calls in a loop — alarms checked once via `alarms.py`
- All stacks deleted by `cleanup_day10.sh` — zero running cost after the capstone

---

## If REVISE: what to change

None — PASS.

**Next iteration prompt addition:** N/A (PASS)

---

*Pass bar: ≥12/15 AND every dim ≥2.  This artefact scores 15/15.*
