# Day 7 Lab 4 evidence - akhil (sandbox 654654228171)

## The poison event
- `publish_events.py --run akhil-d7-002 --poison`: 14 events, 11 via API (all 200), + poison `evt-PZN002-01`
  (ticket not in ref/bookings.json; correlation_id akhil-d7-002-PZN002).
- Decider: BookingNotFound -> event.retrying at attempts 1-4 (~30s apart), event.dead_lettering at attempt 5.
- dlq_watch.py: `dlq.observed 2026-12-03T06:38:57Z message_id 6465fdf8-... (body not read)` -> OBS log group.
- DLQ alarm `accelya-m7-akhil-dlq-not-empty`: OK -> ALARM; ops-inbox received the alarm notification.

## Dead-letter trail (day7/queries/dead_letter_trail.query)
trail.py akhil-d7-002-PZN002 -> 6 rows, trail 7/7 MEETS THE STANDARD:
  attempt 1..4 event.retrying BookingNotFound -> attempt 5 event.dead_lettering -> dlq.observed (same message_id, later ts)
  every line: correlation_id, message_id, attempt, error_type, error_code, boundary, service, code_version=4b727fc.
  No payload fields - the trail is rebuilt from logs alone.

## check_decisions akhil-d7-002: 13/14 - and the 14th is CORRECT behaviour
- expected: `unknown` story evt-PLJEN8-01 -> R-UNKNOWN
- got: refund.conflict R-CONFLICT (WARNING, ts 06:36:18, ticket 098-7700000137)
- Root cause: ref/bookings.json places TWO tickets under pnr PLJEN8 (...136 and ...137). Run akhil-d7-001 already
  decided `evt-PLJEN8-01` for ticket ...136 (flex, R-FLEX). The d7-002 unknown story is `evt-PLJEN8-01` again -
  same event_id, different payload -> idempotency conflict, stored decision untouched, escalated to a human.
  The checker assumes a fresh sandbox where that event_id is unseen; on a shared sandbox this is a correct R-CONFLICT.
- Design note for the course: event_id = evt-<pnr>-<n> collides for multi-ticket PNRs across runs; the decider's
  conflict path is exactly the safety net for that.

## poison verdict
`dead_lettering after attempts [1, 2, 3, 4, 5]` - the poison event dead-lettered as expected.
