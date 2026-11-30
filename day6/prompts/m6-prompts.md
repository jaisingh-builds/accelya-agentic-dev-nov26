# M6 prompts (Copilot Chat or Devin)

Attach as context first: `AGENTS.md`, `docs/REFERENCE_ARCHITECTURE.md` (sections 3 and 6, hops 1-5),
`docs/LOGGING_CONTRACT.md`.

---

## Part A - the event contract (Lab 2)

Also attach: `day6/data/schema_cases.json`, `day6/src/consumer/schemas/cancellation-event.v1.json` (the stub),
`day2/data/cancellation_events.json`.

**Role.** You are the owner of an airline refund event contract that two teams depend on: the API producer and the
refund consumer.

**Task.** Write `cancellation-event.v1.json`: one JSON Schema that API Gateway uses as its request model AND the
Lambda uses as its validator. Return the complete file only.

**Constraints.**
- JSON Schema **draft-04** (`"$schema": "http://json-schema.org/draft-04/schema#"`): API Gateway models accept only draft-04.
  So: no `if/then`, no `const`, no `format` you rely on - use `pattern`, `enum`, `type`, `required`.
- Fields and rules: `docs/REFERENCE_ARCHITECTURE.md` section 3, plus a required `schema_version` matching `^1\.[0-9]+$`.
- `event_type` is only `cancellation` on this route. `departure_status` is `scheduled` or `departed`.
- `fare_amount` is a **string** with exactly two decimals (`"8450.00"`); a JSON number is invalid.
- `cancellation_timestamp` is UTC with a trailing `Z`. `journey_date` is `YYYY-MM-DD`.
- `passenger_name` and `contact_email` are allowed (optional strings with a max length).
- `additionalProperties` must not be `false`: a 1.x minor version may ADD optional fields.

**Output format.** The schema, then three lines: which case in `schema_cases.json` is easiest to get wrong, why draft-04,
and what a 2.0 would mean for consumers.

---

## Part B - the consumer handler (Lab 3)

Also attach: `day6/src/consumer/handler.py` (the stub, whose docstring is the specification), `config.py`, `contract.py`,
`archive.py`, `log.py`, `day6/tests/test_consumer.py`.

**Role.** You are a backend engineer writing an SQS FIFO consumer for refund events in AWS Lambda (Python 3.12,
Powertools 3.41).

**Task.** Replace the stub `handler.py`. Use only the given modules plus `boto3` and
`aws_lambda_powertools.utilities.batch` (`SqsFifoPartialProcessor`, `process_partial_response`).

**Constraints.**
- Archive EVERY raw record of the batch with `archive.archive_batch` BEFORE any other logic. If it raises: log
  `batch.archive_failed` (ERROR, `error_type`, `record_count`) and re-raise.
- `correlation_id` comes from `messageAttributes.correlation_id.stringValue`, validated against the contract pattern.
  Never from the body. Missing or invalid: mint `m6-<12 hex>` and log `correlation_id.missing` (WARNING).
- `contract.validate`: a malformed event is a DATA problem: log `event.rejected` (WARNING, `error_code`), don't raise.
- `contract.check_version`: an unsupported `schema_version` is a DEPLOYMENT problem: log `event.unsupported_version`
  (ERROR, `error_type`, `error_code` = the version) and raise, so the record is retried and can reach the DLQ.
- Accepted: log `event.accepted` with `event_id`, `event_type`, `pnr`, `ticket_number`, `message_id`, and
  `boundary` = `sqs(refund_events)->lambda(refund_consumer)`.
- `SqsFifoPartialProcessor(skip_group_on_error=True)`, and set the processor's `raise_on_entire_batch_failure = False`.
- Logging: only keys from `docs/logging-contract.json`. Never a fare, a name, an email or the body.

**Output format.** The file, then: what happens to the other PNRs in a batch when one record raises, and why the
archive call comes first.
