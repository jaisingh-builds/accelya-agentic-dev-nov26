# Lab 3 · Incident note

Learner: `darshan`  ·  Incident code: **none issued** (no trainer code available for this session)  ·  Injected at (UTC):
`2026-12-09 14:35:15`  ·  Run id: `darshan-d10-uh1`

> **Not the sealed Lab 3 exercise.** With no incident code, I injected a known fault myself: one well-formed
> cancellation for ticket `098-9900000001`, which is not in the booking reference (`day10/capstone/unhappy_paths.py
> poison`). I knew the cause, so this is NOT a blind diagnosis; it records how the telemetry and the alarms behaved
> against my Lab 1 arithmetic. The real Lab 3 still needs a trainer code.

**Line 1 - what broke, at which boundary** (`source -> target`, as in the reference architecture):
`sqs(refund_events) -> lambda(decider)`, step 5d (load booking): the decider can't find the booking for the ticket and
raises `BookingNotFound`, which it treats as retryable (the booking sync may be late), so the message goes round the
queue until the DLQ.

**Line 2 - the evidence** (the first alarm that fired and when; the log line or metric that confirms it):
`accelya-m8-darshan-oldest-message-age` OK -> ALARM at **14:42:05Z** (305 s), confirmed by the decider's
`event.retrying` lines, attempts 1-4 at 14:35:15 / 14:38:14 / 14:41:14 / 14:44:14 (`error_type BookingNotFound`,
`error_code booking_not_found`, same correlation_id `darshan-d10-uh1-poison-PZNDRS`), then `event.dead_lettering`
attempt 5 at 14:47:14 and `dlq-not-empty` OK -> ALARM at **14:52:27Z**.

| Question | Answer |
|---|---|
| First signal you saw (alarm, dashboard widget or log line) and its time | The first log line: `event.retrying` attempt 1 at 14:35:15 (ERROR). First alarm: `oldest-message-age` at 14:42:05Z |
| Time from inject to that first signal | Log line: seconds. Alarm: **6 min 50 s**. Lab 1 row 3 predicted "around minute 6": after the 2nd failed receive the message is > 300 s old |
| Which alarm SHOULD have fired first and didn't, if any | None missing: `oldest-message-age` is the designed lead, `dlq-not-empty` the confirmation **10 min 22 s** later (predicted ~9). `decider-errors` correctly stayed OK: the record failure is reported per record (`ReportBatchItemFailures`), so `Errors` doesn't move (Lab 1 row 6) |
| Customer impact while it lasted (which refunds were late or held, and why none were wrongly paid) | One cancellation (PNR PZNDRS) held, then in the DLQ: no decision, no refund, nothing emitted. Every other PNR kept flowing: FIFO holds only the failing PNR's group. Nothing can be wrongly paid: the decider raises before deciding |
| Recovery: the fresh run (`$L-d9-003`) traced end to end (paste one line per component) | Not run: there was no configuration to restore (the fault was in the data). The traffic round `darshan-d9-001` traced m4 / m5 / m8 end to end before it |
| Recovery: `queues.sh` counts, and the disposition of every failed item (redrive / re-copy / delete one verified message / a person decides) | refund-events 0 / 0, **refund-events-dlq 1**, processor DLQ 0. Disposition: **don't redrive** — the ticket doesn't exist in the booking reference, so a redrive would fail 5 more times. A person checks with the booking team; if the ticket is real, fix the reference data first, then redrive; if not, record it and delete that one verified message by its receipt handle (never purge). Left in place here: the cleanup deletes the stack |
| Alarms: state at the end, and when each cleared (they clear on their own windows) | `oldest-message-age` ALARM 14:42:05 -> OK 14:52:05 (the message left the queue); `dlq-not-empty` ALARM from 14:52:27 (stays until the DLQ is empty); the other 5 OK throughout |

**After the reveal - was my boundary right?** n/a: self-injected, the cause was known in advance.

**One change to an alarm or the dashboard that would have made this faster:**
Show the decider's `event.retrying` count on the dashboard as a metric (a metric filter on `message = event.retrying`)
next to the queue-age widget, and alarm on it at > 0 for 3 minutes: it would have fired around 14:41, about a minute
before `oldest-message-age`, and it names the cause (`error_type`) instead of only the symptom (age).

Evidence (collected 2026-12-09):
```
poison  2026-12-09T14:47:14.608Z  event.dead_lettering  attempt 5  BookingNotFound / booking_not_found  code_version 18d00e6
  poison  events DLQ: 1 visible
  PASS  stale: A decided, not stale (MANUAL_REVIEW R-NOMODEL)
  PASS  stale: B (earlier timestamp) = REJECT R-STALE
  PASS  stale: ticket item unchanged by B (and still unchanged now)
  PASS  poison: every attempt is BookingNotFound
  PASS  poison: attempts 1-4 event.retrying, attempt 5 event.dead_lettering
  PASS  poison: the message reached the events DLQ
unhappy paths: 6/6 PASS
```
```
ALARM             since 14:52:27Z  accelya-m8-darshan-dlq-not-empty
      Threshold Crossed: 1 datapoint [1.0 (09/12/26 14:50:00)] was greater than the threshold (0.0).
      14:52:27Z  Alarm updated from OK to ALARM
      14:06:27Z  Alarm updated from INSUFFICIENT_DATA to OK
  OK                since 14:52:05Z  accelya-m8-darshan-oldest-message-age
      14:52:05Z  Alarm updated from ALARM to OK
      14:42:05Z  Alarm updated from OK to ALARM
      14:05:05Z  Alarm updated from INSUFFICIENT_DATA to OK
  OK                since 14:06:01Z  accelya-m8-darshan-queue-depth
      14:06:01Z  Alarm updated from INSUFFICIENT_DATA to OK
  OK                since 14:14:58Z  accelya-m9-darshan-batch-failures
      14:14:58Z  Alarm updated from INSUFFICIENT_DATA to OK
  OK                since 14:15:39Z  accelya-m9-darshan-container-task-failed
      14:15:39Z  Alarm updated from INSUFFICIENT_DATA to OK
  OK                since 14:14:53Z  accelya-m9-darshan-decider-errors
      14:14:53Z  Alarm updated from INSUFFICIENT_DATA to OK
  OK                since 14:15:40Z  accelya-m9-darshan-inference-error-rate
      14:15:40Z  Alarm updated from INSUFFICIENT_DATA to OK
7 alarm(s), 1 in ALARM
```
```
alarm  14:05:05Z  accelya-m8-darshan-oldest-message-age: INSUFFICIENT_DATA -> OK  (Threshold Crossed: no datapoints were received for 1 period and 1 missing datapo)
  alarm  14:06:01Z  accelya-m8-darshan-queue-depth: INSUFFICIENT_DATA -> OK  (Threshold Crossed: no datapoints were received for 3 periods and 3 missing datap)
  alarm  14:06:27Z  accelya-m8-darshan-dlq-not-empty: INSUFFICIENT_DATA -> OK  (Threshold Crossed: no datapoints were received for 1 period and 1 missing datapo)
  alarm  14:14:53Z  accelya-m9-darshan-decider-errors: INSUFFICIENT_DATA -> OK  (Threshold Crossed: 3 out of the last 3 datapoints [0.0 (09/12/26 14:13:00), 0.0 )
  alarm  14:14:58Z  accelya-m9-darshan-batch-failures: INSUFFICIENT_DATA -> OK  (Threshold Crossed: 1 datapoint [0.0 (09/12/26 14:13:00)] was not greater than th)
  alarm  14:15:39Z  accelya-m9-darshan-container-task-failed: INSUFFICIENT_DATA -> OK  (Threshold Crossed: no datapoints were received for 1 period and 1 missing datapo)
  alarm  14:15:40Z  accelya-m9-darshan-inference-error-rate: INSUFFICIENT_DATA -> OK  (Threshold Crossed: 5 out of the last 5 datapoints were not greater than the thre)
  alarm  14:42:05Z  accelya-m8-darshan-oldest-message-age: OK -> ALARM  (Threshold Crossed: 1 datapoint [305.0 (09/12/26 14:40:00)] was greater than the )
  alarm  14:52:05Z  accelya-m8-darshan-oldest-message-age: ALARM -> OK  (Threshold Crossed: 1 datapoint [0.0 (09/12/26 14:50:00)] was not greater than th)
  alarm  14:52:27Z  accelya-m8-darshan-dlq-not-empty: OK -> ALARM  (Threshold Crossed: 1 datapoint [1.0 (09/12/26 14:50:00)] was greater than the th)
10 message(s) on accelya-m8-darshan-ops-inbox
```
```
accelya-m8-darshan-refund-events.fifo            visible 0    in flight 0
  accelya-m8-darshan-refund-events-dlq.fifo        visible 1    in flight 0
  accelya-m4-darshan-processor-dlq                 visible 0    in flight 0
In flight > 0: a held record becomes visible again after the 180 s visibility timeout and is retried.
```
