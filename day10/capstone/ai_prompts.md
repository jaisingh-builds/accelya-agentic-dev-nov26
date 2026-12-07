# Row 12 — AI Use Evidence

**Rule:** AI is allowed. Keep the prompts you used AND at least one AI output you rejected and why.

---

## Prompt 1 — Writing the SQL reconciliation query

**What I asked:**
> "Write an Athena SQL query that joins the `archive` table (which has `body` as a JSON string containing `event_id`) with the `decisions` table on `event_id`. Filter both tables where `correlation_id LIKE '<run>%'`. Show each event_id, how many times it was decided, and a status column: OK if decided exactly once, MISSING if not in decisions, OVERLAP if decided more than once."

**AI first output (REJECTED):**

```sql
-- AI generated version — REJECTED
SELECT a.event_id, COUNT(d.event_id) as cnt,
  IF(COUNT(d.event_id) = 1, 'OK', IF(COUNT(d.event_id) = 0, 'MISSING', 'OVERLAP')) as status
FROM archive a
LEFT JOIN decisions d ON json_extract(a.body, '$.event_id') = d.event_id
WHERE a.correlation_id = '{run}'
GROUP BY a.event_id
```

**Why I rejected it:**
1. Used `json_extract()` which returns a `json` type — Athena's JsonSerDe already parses the body fields; must use `json_extract_scalar()` for string comparison
2. Used `= '{run}'` instead of `LIKE '{run}%'` — the correlation_id includes `-batch`, `-job`, and `-<PNR>` suffixes so an exact match misses most rows
3. Used `IF()` instead of `CASE WHEN` — `IF()` is not standard SQL and Athena's behaviour with NULL values is unreliable
4. Used `a.event_id` in `GROUP BY` but `archive` stores the event_id inside the JSON body, not as a top-level column — the query would not compile

**My corrected version:** `day10/capstone/sql/11_all_decided.sql` — uses `json_extract_scalar`, `LIKE '{run}%'`, `CASE WHEN`, and a CTE for clarity.

---

## Prompt 2 — Writing the replay wait logic

**What I asked:**
> "Write Python code to poll CloudWatch Logs filter_log_events until `refund.duplicate_skipped` messages appear for a replay run, with a timeout of 120 seconds and a 5-second interval."

**AI first output (accepted with minor edits):**

```python
def wait(cw, log_group, prefix, expected, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = cw.filter_log_events(logGroupName=log_group,
            filterPattern=f'{{$.message = "refund.duplicate_skipped"}}',
            limit=50)
        if len(resp['events']) >= expected:
            return True
        time.sleep(5)
    return False
```

**Changes I made before using it:**
1. Added `&& $.correlation_id = "{replay_prefix}*"` to the filter pattern — without this it would match duplicate_skipped from OTHER runs and return prematurely
2. Added structured logging (`info(...)`) around the polling loop so the evidence appears in my own log stream
3. Wrapped the `filter_log_events` call in a `try/except ClientError` to handle `ResourceNotFoundException` (log group not yet created) gracefully

---

## Prompt 3 — Capstone flow structure

**What I asked:**
> "Design the structure of a Python script that runs the Day 10 capstone pipeline: upload a CSV, wait for a Lambda manifest, copy to a second S3 bucket, run an ECS task, warm a SageMaker endpoint, post cancellation events, and poll DynamoDB for decisions."

**AI output (used as skeleton, heavily modified):**
The AI suggested using `asyncio` for the steps. I rejected this approach because:
- The steps are strictly sequential (ECS cannot run before the file is copied; events cannot be posted before the endpoint is warm)
- `asyncio` would add complexity with no benefit and no existing asyncio usage in the repo
- I rewrote it as plain sequential functions with explicit logging, matching the repo's style

---

*This file is kept as evidence for Row 12 of the capstone scorecard.*
