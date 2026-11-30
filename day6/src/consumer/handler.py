"""Lambda entry point for the refund-events FIFO queue (Module 6). Lab 3: you write this with your assistant.

Prompt: day6/prompts/m6-prompts.md, Part B. Contract for the file:
  - module-level: CFG = load_config(); logger = build_logger(...); firehose = boto3.client("firehose");
                  VALIDATE = load_validator(CFG.schema_path)
  - handler(event, context), decorated with @logger.inject_lambda_context(clear_state=True)
  - per batch:  archive EVERY raw record with archive.archive_batch BEFORE any other logic; if it raises, log
                batch.archive_failed (ERROR, error_type) and re-raise
  - per record: correlation_id from messageAttributes.correlation_id (never from the body), else mint m6-...
                and log correlation_id.missing (WARNING)
                contract.validate -> malformed: log event.rejected (WARNING, error_code), do NOT raise
                contract.check_version -> unsupported: log event.unsupported_version (ERROR) and RAISE
                otherwise log event.accepted with event_id, event_type, pnr, ticket_number, message_id
  - partial batch: SqsFifoPartialProcessor(skip_group_on_error=True) + process_partial_response, with the processor's
                raise_on_entire_batch_failure set to False (return the failures even when every record failed)
Tests: python3 day6/tests/run_tests.py
"""


def handler(event, context):
    raise NotImplementedError("Lab 3: implement handler")
