# Day 6 Lab 4 evidence - akhil (sandbox 478067374749)

## 1. A 1.1 event becomes a poison message
- `publish_events.py --run akhil-d6-002 --v11 1`: 14 events, all HTTP 200 (API schema accepts 1.x).
- PNR `7C62CQ` got `evt-7C62CQ-02` as schema 1.1; consumer accepted only 1.0.
- Lambda logs: `event.unsupported_version` for `evt-7C62CQ-02`, repeated across 5 receives
  (in SQS group `7C62CQ`, so `evt-7C62CQ-03` waited behind it).
- DLQ poll `0 0 0 0 1 1` (~2.5 min): after maxReceiveCount the event moved to
  `refund-events-dlq.fifo`. peek_queue: `group 7C62CQ, schema 1.1, cid akhil-d6-002-7C62CQ` preserved.
- All other PNRs processed normally - the poison event only blocked its own group.

## 2. The fix (tolerant reader)
- 1.1 only ADDS optional `channel` -> backward compatible -> accept it instead of new code.
- `sam deploy --parameter-overrides AcceptedSchemaVersions=1.0,1.1` (env var only, no code change).
- Verified: `get-function-configuration` -> `ACCEPTED_SCHEMA_VERSIONS = 1.0,1.1`.

## 3. Redrive and the ordering lesson
- `start-message-move-task` on the DLQ -> COMPLETED, moved 1.
- Redriven `evt-7C62CQ-02` now accepted as 1.1; DLQ back to 0.
- `check_order.py akhil-d6-002`:
      ✓ 3M2Y95: 01 -> 02 -> 03     ✓ 52KUJ5: 01
      ✗ 7C62CQ: 01 -> 03 -> 02
      ✓ BW4WWU / TDXHQ6: 01 -> 02   ✓ ZDYBV9: 01 -> 02 -> 03
- The X is the lesson: 03 waited while 02 was retried, processed once 02 left for the DLQ,
  and redriven 02 arrived AFTER 03. FIFO guarantees order of *delivery*, not order of *completion*.

## Module 7 takeaway
A redriven event can be processed after newer events of the same PNR. Downstream must order
by the business timestamp (`cancellation_timestamp`), not arrival order - treat 02 as an
out-of-order, older fact and reconcile state accordingly (event-sourced fold / last-writer
by business timestamp), never assume queue order equals business chronology.
