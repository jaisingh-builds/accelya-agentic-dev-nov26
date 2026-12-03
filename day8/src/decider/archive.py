"""Step 5a of the reference architecture: archive the RAW batch to Firehose before any logic.

Every record goes in, valid or not, so a replay (Module 10) can rebuild any decision from the archive.
One PutRecordBatch per batch; failed entries are retried once; if any still fail, raise ArchiveError and the
whole batch goes back to the queue (nothing was processed yet, so a retry is safe).
"""
import json


class ArchiveError(Exception):
    pass


def archive_line(record, correlation_id):
    """One JSON line per SQS record: identifiers + the raw body, exactly as received."""
    return (json.dumps({"message_id": record["messageId"],
                        "correlation_id": correlation_id,
                        "sent_timestamp": record.get("attributes", {}).get("SentTimestamp"),
                        "message_group_id": record.get("attributes", {}).get("MessageGroupId"),
                        "body": record["body"]}, separators=(",", ":")) + "\n").encode("utf-8")


def archive_batch(firehose, stream, lines):
    """lines: list of bytes. Returns the number archived. Raises ArchiveError if any entry fails twice."""
    pending = [{"Data": line} for line in lines]
    for _ in range(2):
        if not pending:
            break
        resp = firehose.put_record_batch(DeliveryStreamName=stream, Records=pending)
        if resp.get("FailedPutCount", 0) == 0:
            pending = []
            break
        pending = [rec for rec, res in zip(pending, resp["RequestResponses"]) if "ErrorCode" in res]
    if pending:
        raise ArchiveError(f"{len(pending)} records not archived")
    return len(lines)
