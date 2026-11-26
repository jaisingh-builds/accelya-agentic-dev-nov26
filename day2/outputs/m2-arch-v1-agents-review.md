# Review of `m2-arch-options-v1.md` against AGENTS.md

**Rules used:**
- `AGENTS.md`
- `docs/LOGGING_CONTRACT.md` and `docs/logging-contract.json` (AGENTS.md L21–22)
- `docs/service-boundary-6q.md` (L29)
- `glossary/airline.md` (L9)
- `docs/HITL_REVIEW_TEMPLATE.md` (L31–32)

**Line references:** "v1 Lnn" = line in `day2/outputs/m2-arch-options-v1.md`. "AG Lnn" = line in `AGENTS.md`.
**Marker:** † = AWS behaviour stated from memory; check it in the AWS docs before relying on it.

## Defects

| # | v1 line | Rule broken (AG line) | Defect | Failure mode | Fix |
|---|---|---|---|---|---|
| D1 | L141, L149, L165 | Vocabulary (AG L8: never `item`) | The design calls the DynamoDB row a "decision item" / "DynamoDB item" | The word moves into code and attributes (`item`, `item_count`, `get_item_for…`), which fails vocabulary review and the HITL Correctness score | Call it a **decision record**. Only the AWS API names (`PutItem`, `TransactWriteItems`) keep "Item" |
| D2 | L247 | Naming (AG L18: every resource starts `accelya-m<module>-<learner>-`) | Glue database `accelya_m2_<L>` uses underscores | Cleanup scripts, tag- or prefix-based IAM conditions and cost reports that match `accelya-m2-<L>-` miss it, so it becomes an orphan resource. A sandbox SCP keyed on the prefix may deny creating it | Athena/Glue names allow only `_`†, so record it as a **named exception** and add the tag `Name=accelya-m2-<L>-settlement-db` so prefix tooling still finds it |
| D3 | L84 | Six questions for **every** hop (AG L29) | The three core hops are covered only by a link to another file. Hops the design implies (metric filter → alarm, Firehose `errors/` → anyone, redrive DLQ → source) are not answered | The reviewer cannot check the whole flow in one document. The FIFO and idempotency changes made after Option A never reach the referenced hop answers, so they go stale | List **every** hop in one document (see v2 §3) |
| D4 | L149 | Logging contract required keys (AG L21–22) | The log keys listed are `level, service, correlation_id, message_id, message`. **`ts` and `boundary` are missing** | `check_logs.py` flags every line, so Observability scores at most 1 and the HITL verdict is REVISE | State the six required keys `ts, level, service, correlation_id, boundary, message` and only the optional keys from `logging-contract.json` |
| D5 | L60 | Explicit error paths (AG L24); no raw exception messages (AG L23) | The ERROR metric filter is defined, but no ERROR line is required to carry `error_type`, and nothing bans logging `str(exc)` | ERROR lines without `error_type` break the contract. `str(ClientError)` puts table ARNs (account ids) and validation text into logs | Each ERROR line carries `boundary` + `error_type` (class or classification) + optional `error_code`, never the exception text. Add an error catalogue (v2 §5) |
| D6 | L141–143 | Explicit error paths (AG L24) | Every failure is treated as "poison → DLQ". There is no defined path for `ConditionalCheckFailedException` (a duplicate), throttling, or a validation failure | A redelivered message that was already processed fails the conditional put, falls into a generic `except`, retries 3× and lands in the DLQ: a false alarm, and an operator may redrive it | Error catalogue: duplicate = success (INFO), throttle = retry, invalid = park (v2 §5) |
| D7 | L147 vs L91 | IAM never `*` (AG L19) | Claims "never `*`", but `dynamodb:ListStreams` does not support resource-level permissions† | The template either fails review (`Resource: "*"`) or fails at deploy (the Pipe cannot list streams) | Give the Pipe the **stream ARN** directly and grant only `DescribeStream`, `GetRecords`, `GetShardIterator` on it. Drop `ListStreams` |
| D8 | L151 | IAM never `*` (AG L19) | SAM `DeploymentPreference` (CodeDeploy canary) creates a role with the AWS managed policy `AWSCodeDeployRoleForLambda`, which uses `Resource: "*"`† | An IAM `*` arrives through a managed policy nobody reads, and the HITL Security score fails | Pass your own `DeploymentPreference.Role`, scoped to the function alias ARN and the rollback alarm ARNs |
| D9 | L146, L56 | No public S3 buckets (AG L14) | Bucket hardening is never stated, and cross-account access for the settlement team (implied) adds a bucket policy | A wrong bucket policy written for cross-account reads can expose the lake. No Block Public Access means no backstop | Block Public Access on every bucket (and at account level), bucket-owner-enforced, deny non-TLS, principal-scoped cross-account statements |
| D10 | L111, L56 | No account ids or secrets in code; config from env vars (AG L20) | ARNs are shown as literals (`arn:...:accelya-m2-<L>-…`), and the alert email or Chatbot target has no stated source | A developer pastes the account id into the template or code, or hard-codes the on-call email | Build ARNs with `!Sub`/`AWS::AccountId`. The alert email is a SAM parameter. The Lambda reads table and queue names from env vars |
| D11 | L100, L169 | Money is Decimal, never float (AG L25) | `refund_amount` goes JSON → Parquet with no column type given | If the Glue column is `double`, Athena sums floats, and the settlement totals drift by rounding: the float problem AG L25 bans, moved downstream | Glue column `decimal(12,2)` (verify Firehose JSON→Parquet conversion†), or store `refund_amount_minor` as `bigint` + `currency` |
| D12 | L337 (+ `m2-handler-prompt-eg.md`) | Logging contract value rules (AG L21–22) | `PENDING_REVIEW` is still an open option. The handler prompt example uses `R-AIRLINE-DISRUPTION` | The contract's `decision` enum has 3 values and `refund_rule_id` must match `^R-[A-Z]{3,12}$`. Both values break **every** log line that carries them | Keep 3 decisions. Rename the rule to `R-DISRUPTION`. New rule ids must fit the pattern |
| D13 | L12–L61, L151 | IaC with SAM, no console click-ops (AG L12) | SAM is mentioned only for the Lambda deployment. The Pipe, Firehose, Glue table, Athena workgroup, Scheduler, alarms and SNS have no IaC mapping | They get created in the console ("just for the lab"), cannot be reproduced, and drift between environments | Map every resource to a SAM/CloudFormation type (v2 §8) |
| D14 | L44, L52, L119 | Vocabulary and glossary (AG L6–9) | Reports are "per day". The glossary defines settlement as the **weekly BSP cycle** (`bsp_cycle`, `settlement_id`), and the design never uses them | Reports don't line up with the cycle the settlement team actually reconciles, so someone hand-builds weekly totals | Carry `settlement_date` **and** `bsp_cycle` on each decision record. Report per `bsp_cycle` as well as per day |
| D15 | L149 vs Day-1 7-day retention | Consistency with platform rules (AG L12–14, CLAUDE.md) | 30-day log retention in prod, with no per-environment parameter | The sandbox stack is deployed with 30 days: more cost than the course norm, and logs outlive the course | `LogRetentionDays` parameter: 7 in the sandbox, set per environment for prod |
| D16 | Whole doc | Human review before merge (AG L31–32) | No `reviews/HITL_REVIEW-<artefact>.md`, and the open decisions (§6) are not scored or blocking | The design is merged or built without the mandatory review, and open decisions are found during the build | Copy the template to `reviews/HITL_REVIEW-m2-arch.md`. Score the 5 dimensions. Make the open decisions blocking items |
| D17 | L19, L57 | Explicit error paths (AG L24) | DLQs exist for the main queue, Pipe and Scheduler, but only the main DLQ has an alarm (L57). Firehose `errors/` is not watched | A failure moves into a quiet DLQ and nobody acts on it. Stream records expire after 24 h, so the data is lost for good | Alarm on every DLQ and on `errors/` objects, through SNS (v2 §7) |

## What passes

| Rule (AG line) | Evidence |
|---|---|
| Region us-east-1 (L12) | v1 L10 |
| Python 3.12 (L12) | v1 L27 |
| Lambda count and memory (L14) | 1 function, 256 MB (v1 L27) |
| Money as Decimal in the Lambda (L25) | v1 L145 |
| No payloads or PII in logs (L23) | v1 L144 |
| No speculative abstraction (L26) | One plain Lambda, no frameworks |

## Score if v1 were submitted to the HITL template

| Dim | Score | Why |
|---|---|---|
| Correctness | 1 | Double refund per ticket and ordering after a DLQ move (see `m2-arch-options-v1-review.md` 1.1–1.2); D6, D11 |
| Security | 1 | D7, D8, D9, PII in queues |
| Observability | 1 | D4 (contract non-conformant caps it at 1), D5, D17 |
| Scalability | 2 | FIFO + on-demand is fine, but the disruption peak is untested |
| Cost | 2 | Estimate exists, but it is optimistic and covers one environment |
| **Total** | **7/15** | **REVISE** (needs ≥12 and every dimension ≥2) |

Fixes for every defect above are built into `m2-arch-design-v2.md`.
