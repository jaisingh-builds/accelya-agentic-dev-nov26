# M6 review - <reviewer-id> reviewing <author-id> (branch day6-<author-id>)

| # | Dimension | Score 1-5 | Evidence (file:line or command output) |
|---|-----------|-----------|----------------------------------------|
| 1 | Schema: draft-04, fare as a 2-decimal string, schema_version required, 1.x can add fields (30/30) |  |  |
| 2 | Handler: archive first, correlation from the attribute, data errors logged not raised, version errors raised |  |  |
| 3 | FIFO partial batch: skip_group_on_error=True, no raise when the whole batch fails |  |  |
| 4 | Lab 3 evidence: HTTP 400 for the invalid event, CONFORMANT, per-PNR order OK, archive file read |  |  |
| 5 | Lab 4 evidence: 5 retries, DLQ 1, fix before redrive, DLQ 0, the 01 -> 03 -> 02 explained |  |  |

**Logging contract conformance (mandatory):** pass / fail - evidence:

**Verdict:** approve / changes requested

**The one fix that matters most:**
