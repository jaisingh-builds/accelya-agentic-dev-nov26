# Part B · Improvement backlog

Participant: chandra

Prepared from scope gaps and assistant-assisted self-review. Peer review and trainer critique have NOT happened; add their findings afterwards rather than attributing this draft to them.

| # | Improvement | Source | Area | Effort | Before production? |
|---|---|---|---|---|---|
| 1 | Replace seeded bookings with versioned booking/ticket-issue events, validate contracts and preserve identifier-only lineage across the batch boundary. | Capstone scope; LABS.md lines 7–10 | Integration | L | Yes before claiming end-to-end booking integration |
| 2 | Match issued tickets, approved refunds and actual remittance/payment acknowledgements; keep projected settlement visibly distinct from settled funds. | Capstone scope; LABS.md lines 7–10 | Money | L | Yes before actual settlement |
| 3 | LIVE VERIFICATION COMPLETE on 2026-12-09: recovered m4/m8, reused m5/m10, six decisions, all SQL successful, six replay outcomes and unchanged durable hashes. Retain trace-note evidence; independently confirm credential rotation and obtain human sign-off. | Live trace note; self-review update | Verification/security | M | Verification done; human acceptance pending |
| 4 | Provide an authenticated manual-review workflow with a named owner, approval audit trail, idempotent resolution and review-age escalation. | Self-review row 11 | HITL | L | Yes |
| 5 | Add isolated development/production accounts and CI/CD gates for tests, contract checks, IAM review and approved deployment. | Self-review; workshop deployment model | Delivery/security | L | Yes |
| 6 | Define refund-decision and review-age SLOs; verify queue-age/DLQ alarms and runbooks using controlled failure drills. Retain low-volume inference failures for triage even when they do not page. | Self-review rows 7–8 | Operations | M | Yes |
| 7 | Replace full-bucket/table replay fingerprints with run-scoped immutable evidence indexes and scalable verification; document retention and the 90-day idempotency window. | Replay implementation limitation | Replay/cost | M | Before production volume |
| 8 | Make capstone execution resumable by stage using a durable run record. Current script deliberately refuses a previously started run id; a partially completed run requires investigation, not blind resubmission. | capstone_flow.py safety guard | Recovery | M | Yes |
| 9 | Add an expected-event manifest to analytics, not just archive-vs-decisions reconciliation, so an event missing from both sides is detectable automatically. Until then compare query 11 to all six local plan ids. | SQL verification limitation | Reconciliation | M | Yes |
| 10 | Separate the tiny fixed training fixture from time-sensitive execution; provision fresh synthetic bookings for later dates instead of silently using departed journeys. | make_plan date guard | Test data | S | Before reusing the workshop later |

## First three production increments

1. Establish secure, independently reviewed release and live-evidence gates; no readiness claim from local tests alone.
2. Implement payment/remittance reconciliation and the human-review resolution workflow with durable idempotency and clear ownership.
3. Replace seeded booking integration, add scalable lineage/replay evidence, and run recovery/SLO drills at representative load.

## Prompt reflection (participant to confirm)

The useful constraint pattern was: name the exact repository files and contracts, require an offline test before implementation, preserve original event bodies on replay, compare identities rather than counts, and explicitly prohibit fabricated live evidence. The participant should record their own preferred prompt and the AI output they personally rejected after reviewing this draft.
