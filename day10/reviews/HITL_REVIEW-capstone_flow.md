# HITL_REVIEW — capstone_flow.py

> DRAFT prepared with Claude from the committed code and the run evidence. rohitb confirms or changes each score before
> submitting; the human review is the confirmation, not this draft.

**Artefact:** `day10/capstone/capstone_flow.py`
**Reviewer:** `rohitb`
**Date:** 2026-12-14
**Module:** M10
**Lab:** lab-1 (build and run the flow)

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                                  |
|----------------|-------|--------------------------------------------------------------------------------------------------------------|
| Correctness    |   3   | Run `rohitb-d10-001`: exit 0, 6 tickets, m4 and m5 manifests balanced, 6 POSTs HTTP 200; 21 offline checks pass |
| Security       |   2   | No secrets in code (env vars only), no PII printed; it is a laptop script, so there is no IAM of its own to scope |
| Observability  |   1   | The flow prints plain status lines and exit codes 10-16; it does not write JSON log lines with the contract keys |
| Scalability    |   2   | Resumes from a state file (same bytes, same IDs, no clobber); bounded at 6 tickets; not tested at 10x            |
| Cost           |   2   | Laptop orchestration, nothing always-on; the estate was checked with `cost_check.py`; cost per ticket not measured |
| **TOTAL**      | 10/15 |                                                                                                              |

**Logging contract (from Day 2, mandatory):** not run on the flow. The flow is a command-line tool, and the services it
calls (m4, m5, m8) write the contract lines. A non-conformant artefact scores at most 1 on Observability, so I scored 1.

**Verdict:** REVISE

---

## Per-dimension detail

### Correctness — `3/3`

**Evidence:**
- The flow ran end to end once in the sandbox and every gate passed (m4 manifest, copy, m5 manifest, warm, 6 POSTs).
- The edge cases are tested offline: retry on a dropped connection, the no-clobber copy check, the exit code for each failure.

### Security — `2/3`

**Evidence:**
- Credentials, queue and API values come from `env.sh` variables; nothing is hard-coded and no key is printed.
- Only identifiers and counts are printed, no passenger name or fare. PII is not tagged, so not 3.

### Observability — `1/3`

**Evidence:**
- The status lines are readable for a person but not machine-checkable, and the flow has no `correlation_id` field of its own in a log line.
- Failures are classified by exit code (10 pick, 11 m4, 12 copy, 13 m5, 14 warm, 15 4xx, 16 retries), which helps a script but is not a log.

### Scalability — `2/3`

**Evidence:**
- A second run with the same run id reuses the state file and the same bytes, so a resume does not duplicate work.
- It handles 6 tickets by design. A batch of 6,000 was not tried.

### Cost — `2/3`

**Evidence:**
- It runs on the laptop and starts nothing that stays on. The only paid work is the m5 task and the Lambda calls.
- No cost per ticket is recorded.

---

## If REVISE: what to change

1. **Observability** — print one JSON line per step with `ts`, `level`, `service`, `correlation_id`, `boundary`, `message`, then run `python3 day2/scripts/check_logs.py` on it.
2. **Scalability** — add a larger batch (for example 60 tickets) to the offline test and record the time.
3. **Cost** — record the m5 task seconds and the Lambda duration for the run and divide by 6.

**Next iteration prompt addition:** "Every step of capstone_flow.py writes a JSON log line with the Day 2 contract keys, and the run ends with the count of lines checked."

---

*Pass bar: ≥12/15 AND every dim ≥2.*
