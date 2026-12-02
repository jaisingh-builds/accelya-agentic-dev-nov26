# Logging contract v1.3

Issued on Day 2. Every artefact from Day 2 onwards is reviewed against it, and it is a line item on every HITL review.
Machine-readable version: `docs/logging-contract.json`. Checker: `python3 day2/scripts/check_logs.py`.

## 1. One shape

Every **application log record** is **one JSON object**, at most **2 KB**. Lambda's own platform records
(`START`, `END`, `REPORT`, `INIT_START`…) are not application records and are not checked. `aws logs tail --format short`
prints a timestamp in front of each record; the checker strips it before parsing.

```json
{"ts": "2026-11-24T05:12:09Z", "level": "INFO", "service": "accelya-m2-cancellation",
 "correlation_id": "c-7f3a91", "boundary": "sqs->lambda", "message": "cancellation.decided",
 "event_id": "evt-1001", "fare_class": "K", "refund_rule_id": "R-SAVER", "decision": "APPROVE"}
```

| Key | Rule |
|---|---|
| `ts` | UTC, ISO 8601, ends in `Z` |
| `level` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `service` | `accelya-m<module>-<name>` |
| `correlation_id` | **Mandatory on every line.** Taken from the message attribute or object metadata; minted only if absent |
| `boundary` | The hop this line belongs to, `source->target` (e.g. `sqs->lambda`, `lambda->sts`), or `internal` |
| `message` | A dotted event name, lowercase: `cancellation.decided`, `batch.completed` - never a sentence |

## 2. Identifiers and counts only - never payloads

Allowed extra keys are listed in `logging-contract.json` (`optional`). **Anything else is a violation**, so a payload can't leak in under a new name.

An allowed key isn't a free-for-all either. Every key has a **value rule** (`value_rules`: type, pattern, enum or max length):
`message` must be a dotted event name of at most 64 chars, `decision` one of three values, `pnr` six characters, and so on.
That stops a payload hiding inside an allowed key such as `message`. Objects and arrays are never allowed.
`python3 day2/tests/test_checker.py` proves it with negative tests.

Never log: the event or message body, file rows, passenger names, emails, phone numbers, card data, fare amounts, raw exception messages.

## 3. Levels mean something

| Level | Use for |
|---|---|
| `DEBUG` | Local diagnosis only. Off in deployed functions |
| `INFO` | Boundary crossings and outcomes: received, decided, completed |
| `WARNING` | Recoverable degradation: retried, defaulted, sent to manual review |
| `ERROR` | The failure path. **Must include a non-empty `error_type`** (exception class or classification) |

## 4. Why no payloads

1. **PII.** Logs are read by more people and kept longer than the data store. A passenger name in a log is a data leak.
2. **Cost.** CloudWatch charges per GB ingested. Logging the payload multiplies log volume by the payload size, for every message.
3. **Truncation and loss.** A CloudWatch log event is capped at 1 MB. Big lines get cut or rejected exactly when you need them.

## 5. Lambda platform logs and Powertools (Day 4)

- Platform records (`START`/`END`/`REPORT`) are written by Lambda, not by you. The contract covers only what your code writes.
- From Day 4 we use **Lambda Powertools Logger**. Out of the box it writes `timestamp` (not `ts`) and adds keys such as
  `location`. On Day 4 we configure it (a small custom formatter) to emit exactly this contract's shape, and the checker is how
  you'll prove it. Until then, write records with `json.dumps(dict)`.

## 6. Changing the contract

Need a new key? Open a pull request that edits `logging-contract.json`, bumps `version`, and says why. Don't just log it.

| Version | Day | Change and why |
|---|---|---|
| 1.1 | 2 | Issued. |
| 1.2 | 7 | Adds `code_version` (the deployed git commit, `^[A-Za-z0-9._-]{1,40}$`). The dead-letter trail standard (Module 7) needs every attempt to say which consumer version processed it; nothing in 1.1 could carry that. |
| 1.3 | 8 | Adds `model_version`, `recommendation` (`auto_approve`, `manual_review`, `reject_suggested`, `no_model`), `inference_ms`, `recommendation_count` and **one object**, the EMF block `_aws` (§7). `inference.scored` and `inference.failed` lines **must** carry `event_id`, `model_version`, `recommendation`, `inference_ms` (`inference.failed` also `error_type`, `error_code`). Why: a later accuracy regression must be attributable to a model deployment, and the per-recommendation metric must come from the line itself. |

## 7. Metrics from the log line: Embedded Metric Format (v1.3)

A line may carry one `_aws` block. CloudWatch Logs reads it and creates the metric: no `PutMetricData` call, no metrics
client, no extra permission. The checker allows it only in this shape (`emf` in `logging-contract.json`):

```json
{"ts": "2026-12-02T05:41:07.512Z", "level": "INFO", "service": "accelya-m8-jai-refund-decider", "correlation_id": "jai-d8-001-WK3DEG",
 "boundary": "sqs(refund_events)->lambda(refund_decider)", "message": "inference.scored", "event_id": "evt-WK3DEG-01",
 "recommendation": "manual_review", "model_version": "refund-risk-v1", "inference_ms": 23.4, "recommendation_count": 1,
 "_aws": {"Timestamp": 1796189467512, "CloudWatchMetrics": [{"Namespace": "Accelya/Refunds",
          "Dimensions": [["recommendation"], ["model_version", "recommendation"]],
          "Metrics": [{"Name": "recommendation_count", "Unit": "Count"}, {"Name": "inference_ms", "Unit": "Milliseconds"}]}]}}
```

- Namespace `Accelya/<Name>`. Metric names and units only from the contract: `recommendation_count` (Count), `inference_ms` (Milliseconds).
- Every metric named in `_aws` must have a number on the line; every dimension a string on the line.
- **Dimensions only from low-cardinality keys:** `recommendation`, `model_version`. Never `event_id`, `pnr` or
  `correlation_id`: each distinct value would create a new metric, billed every month.
- The line is still a normal contract line: required keys, value rules, 2 KB, no payloads. The features and the score never go in a log line.

> **No nulls.** If a key has no value, leave it out. `"error_type": null` or `"pnr": null` is non-conformant.
