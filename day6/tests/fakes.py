"""In-memory Firehose, SQS FIFO records and Lambda context for tests. No AWS account, no network."""
import io
import json
import logging


class FakeFirehose:
    def __init__(self):
        self.batches = []            # each: list of decoded lines
        self.fail_entries = 0        # fail the first N entries of the NEXT call
        self.fail_always = False

    def put_record_batch(self, DeliveryStreamName, Records):
        if self.fail_always:
            return {"FailedPutCount": len(Records), "RequestResponses": [{"ErrorCode": "ServiceUnavailableException"}] * len(Records)}
        n, self.fail_entries = self.fail_entries, 0
        ok = Records[n:]
        self.batches.append([json.loads(r["Data"]) for r in ok])
        resp = [{"ErrorCode": "ServiceUnavailableException"}] * n + [{"RecordId": f"r{i}"} for i in range(len(ok))]
        return {"FailedPutCount": n, "RequestResponses": resp}

    def archived(self):
        return [line for b in self.batches for line in b]


def event_body(pnr="QX7P2L", n=1, version="1.0", **over):
    e = {"event_id": f"evt-{pnr}-{n:02d}", "event_type": "cancellation", "schema_version": version, "pnr": pnr,
         "ticket_number": f"098-23045119{n:02d}", "airline_code": "AI", "fare_class": "Y", "od_pair": "BOM-DEL",
         "journey_date": "2026-12-05", "departure_status": "scheduled", "no_show_flag": False, "fare_amount": "8450.00",
         "currency": "INR", "cancellation_timestamp": f"2026-11-30T04:{10 + n:02d}:00Z",
         "passenger_name": "Ananya Rao", "contact_email": "ananya.rao@example.com"}
    if version != "1.0":
        e["channel"] = "agency"
    e.update(over)
    return json.dumps(e)


def sqs_record(body, group="QX7P2L", cid="test-d6-001", mid="m-01", receive=1):
    rec = {"messageId": mid, "receiptHandle": f"rh-{mid}", "body": body,
           "attributes": {"ApproximateReceiveCount": str(receive), "SentTimestamp": "1795900000000",
                          "MessageGroupId": group, "MessageDeduplicationId": mid},
           "messageAttributes": {}, "md5OfBody": "x", "eventSource": "aws:sqs",
           "eventSourceARN": "arn:aws:sqs:us-east-1:111111111111:accelya-m6-test-refund-events.fifo", "awsRegion": "us-east-1"}
    if cid is not None:
        rec["messageAttributes"]["correlation_id"] = {"stringValue": cid, "dataType": "String"}
    return rec


class FakeContext:
    function_name = "accelya-m6-test-refund-consumer"
    memory_limit_in_mb = "256"
    invoked_function_arn = "arn:aws:lambda:us-east-1:111111111111:function:accelya-m6-test-refund-consumer"
    aws_request_id = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


def capture(powertools_logger):
    """Silence a Powertools logger's stdout and collect its lines instead (same formatter)."""
    h = powertools_logger.registered_handler
    cap = Capture()
    cap.setFormatter(h.formatter)
    h.setStream(io.StringIO())
    powertools_logger._logger.addHandler(cap)
    return cap
