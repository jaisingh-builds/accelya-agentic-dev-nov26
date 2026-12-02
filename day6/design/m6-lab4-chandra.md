# M6 Lab 4 - the DLQ cycle (chandra, run chandra-d6-002)

## What happened to group RS52AB

- `evt-RS52AB-01` accepted; `evt-RS52AB-02` carried `schema_version: "1.1"` while the consumer accepted only `1.0`
  -> `event.unsupported_version` (ERROR) raised, record failed.
- FIFO ordering is **per group**: 02 blocked the whole `RS52AB` group, so 03 could not be delivered while 02 was
  retried. Other groups processed normally in the meantime.
- After 5 failed receives, 02 landed on `accelya-m6-chandra-refund-events-dlq.fifo` (peek: group RS52AB,
  receives 6, cid `chandra-d6-002-RS52AB`, schema 1.1). The group unblocked -> `evt-RS52AB-03` accepted.
  Accepted order in the logs: `01 -> 03` (02 missing).
- Fix first: redeployed with `AcceptedSchemaVersions=1.0,1.1` (1.1 only adds optional `channel` - a tolerant-reader
  change, safe to accept). Then redrived the DLQ (`start-message-move-task` COMPLETED, moved 1).
- Redriven 02 was accepted **after** 03. Final arrival order: `01 -> 03 -> 02` - out of business order, by design.
  DLQ depth back to 0.

## For Module 7: how to treat a redriven 02 that is older than 03

Arrival order is not business order. A redriven message is old business time arriving late - the decider must
compare `cancellation_timestamp` against `last_event_ts` in `ticket-state`, never queue position or `now()`:

- `02.cancellation_timestamp < ticket_state.last_event_ts` (i.e. 03 already committed newer state) ->
  **REJECT, `R-STALE`**, still write a decision record, leave state unchanged. Applying it would rewind the ticket.
- Tie on `cancellation_timestamp` -> deterministic tie-break by `event_id` (same rule as REFERENCE_ARCHITECTURE
  section 5).
- The decision stores its pins (`schema_version` among them), so a redrive after a version bump is replayable and
  auditable - but it does not silently change committed state.
