# M6 Lab 4 - schema 1.1, the DLQ, the fix, the redrive (shoaib)

## What happened (run shoaib-d6-002, PNR MWF3UB)
- A producer sent schema 1.1 for evt-MWF3UB-02. The consumer accepted only 1.0, so 02 raised
  `event.unsupported_version` on 5 receives (05:41:07 to 05:43:07, 30 s apart), then went to the DLQ
  (receive count 6 when peeked). The DLQ held 1 message, group MWF3UB, same correlation id.
- While 02 was failing, its group was blocked. When 02 left for the DLQ, 03 was processed (05:43:37): 01 -> 03.
- The other 5 PNRs were unaffected (FIFO orders and blocks per message group only).
- Root cause fixed first: ACCEPTED_SCHEMA_VERSIONS = 1.0,1.1 (1.1 only adds an optional field, so a tolerant
  reader accepts it). Then redrive: task COMPLETED, moved 1; 02 accepted at 05:48:58; DLQ back to 0.
- check_order: MWF3UB 01 -> 03 -> 02, BROKEN. This is expected: the redrive can only append 02 after 03.

## How Module 7 should treat a redriven 02 that is older than 03
- Decide by `cancellation_timestamp` (business time), not by arrival order. Keep `last_event_ts` per ticket_number
  (ticket-state) and compare: the redriven 02 has a timestamp OLDER than 03's, so it is stale.
- Never let a stale event overwrite newer state (REJECT, R-STALE, as in the reference architecture section 5).
  Ties are broken by event_id.
- If the late event matters (a different ticket, or a correction that changes the outcome), it must be applied
  in timestamp order or sent to review, not applied as "latest".
- Make the write conditional (optimistic lock on version) so a redrive racing a live event cannot corrupt state.
- Log the stale decision with event_id and ticket_number only (no amounts).
