"""In-memory DynamoDB, Firehose, SNS, S3, SageMaker Runtime, SQS FIFO records and Lambda context for the Day 8 tests."""
import importlib.util
import io
import json
import logging
import re

from botocore.exceptions import ClientError

import _paths

BOOKINGS = json.loads((_paths.SRC / "ref" / "bookings.json").read_text())["bookings"]


def ticket_of(fare_class=None, currency="INR", below=None, at_least=None):
    """A real ticket from ref/bookings.json matching the filters (deterministic: the first match)."""
    for t, b in sorted(BOOKINGS.items()):
        if fare_class and b["fare_class"] != fare_class:
            continue
        if b["currency"] != currency:
            continue
        amt = float(b["fare_amount"])
        if below is not None and amt >= below:
            continue
        if at_least is not None and amt < at_least:
            continue
        return t
    raise LookupError("no such booking in ref/bookings.json")


def event_dict(ticket, n=1, version="1.0", **over):
    b = BOOKINGS[ticket]
    e = {"event_id": f"evt-{b['pnr']}-{n:02d}", "event_type": "cancellation", "schema_version": version, "pnr": b["pnr"],
         "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
         "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
         "fare_amount": b["fare_amount"], "currency": b["currency"],
         "cancellation_timestamp": f"2026-11-30T04:{10 + n:02d}:00Z",
         "passenger_name": "Ananya Rao", "contact_email": "ananya.rao@example.com"}
    e.update(over)
    return e


def event_body(ticket, n=1, version="1.0", **over):
    return json.dumps(event_dict(ticket, n, version, **over))


def sqs_record(body, group=None, cid="test-d8-001", mid="m-01", receive=1):
    if group is None:
        try:
            group = json.loads(body).get("pnr", "XXXXXX")
        except (ValueError, AttributeError):
            group = "XXXXXX"
    rec = {"messageId": mid, "receiptHandle": f"rh-{mid}", "body": body,
           "attributes": {"ApproximateReceiveCount": str(receive), "SentTimestamp": "1795900000000",
                          "MessageGroupId": group, "MessageDeduplicationId": mid},
           "messageAttributes": {}, "md5OfBody": "x", "eventSource": "aws:sqs",
           "eventSourceARN": "arn:aws:sqs:us-east-1:111111111111:accelya-m8-test-refund-events.fifo", "awsRegion": "us-east-1"}
    if cid is not None:
        rec["messageAttributes"]["correlation_id"] = {"stringValue": cid, "dataType": "String"}
    return rec


def _cancelled(op):
    return ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "Transaction cancelled"},
                        "CancellationReasons": [{"Code": "ConditionalCheckFailed"}]}, op)


class FakeDynamo:
    """Just enough of the low-level DynamoDB client for store.py: get_item, transact_write_items, update_item."""
    KEYS = {"event_id", "ticket_number"}

    def __init__(self):
        self.tables = {}
        self.fail_commits = 0          # cancel the next N transactions (as if another writer got there first)
        self.commits = 0

    def _t(self, name):
        return self.tables.setdefault(name, {})

    @staticmethod
    def _pk(key):
        (k, v), = key.items()
        return v["S"]

    def get_item(self, TableName, Key, ConsistentRead=False):
        item = self._t(TableName).get(self._pk(Key))
        return {"Item": json.loads(json.dumps(item))} if item else {}

    def _check(self, table, pk, cond, values):
        item = self._t(table).get(pk)
        if cond.startswith("attribute_not_exists"):
            return item is None
        m = re.fullmatch(r"version = (:\w+)", cond)
        return item is not None and item["version"]["N"] == values[m.group(1)]["N"]

    def _set(self, table, pk, keyname, expr, names, values):
        item = self._t(table).setdefault(pk, {keyname: {"S": pk}})
        for part in expr.replace("SET ", "", 1).split(","):
            attr, val = [x.strip() for x in part.split("=")]
            item[names.get(attr, attr)] = values[val]

    def transact_write_items(self, TransactItems):
        if self.fail_commits:
            self.fail_commits -= 1
            raise _cancelled("TransactWriteItems")
        for op in TransactItems:
            (kind, body), = op.items()
            pk = body["Item"]["event_id"]["S"] if kind == "Put" else self._pk(body["Key"])
            if "ConditionExpression" in body and not self._check(body["TableName"], pk, body["ConditionExpression"],
                                                                 body.get("ExpressionAttributeValues", {})):
                raise _cancelled("TransactWriteItems")
        for op in TransactItems:
            (kind, body), = op.items()
            if kind == "Put":
                self._t(body["TableName"])[body["Item"]["event_id"]["S"]] = body["Item"]
            elif kind == "Update":
                keyname = next(iter(body["Key"]))
                self._set(body["TableName"], self._pk(body["Key"]), keyname, body["UpdateExpression"],
                          body.get("ExpressionAttributeNames", {}), body["ExpressionAttributeValues"])
        self.commits += 1
        return {}

    def update_item(self, TableName, Key, UpdateExpression, ExpressionAttributeValues, ExpressionAttributeNames=None):
        self._set(TableName, self._pk(Key), next(iter(Key)), UpdateExpression, ExpressionAttributeNames or {},
                  ExpressionAttributeValues)
        return {}


class FakeFirehose:
    def __init__(self):
        self.batches = []            # archive: each a list of decoded lines
        self.records = []            # decisions: decoded records from put_record
        self.inference = []          # Module 8: decoded inference records (the inference stream)
        self.fail_always = False

    def put_record_batch(self, DeliveryStreamName, Records):
        if self.fail_always:
            return {"FailedPutCount": len(Records), "RequestResponses": [{"ErrorCode": "ServiceUnavailableException"}] * len(Records)}
        self.batches.append([json.loads(r["Data"]) for r in Records])
        return {"FailedPutCount": 0, "RequestResponses": [{"RecordId": f"r{i}"} for i in range(len(Records))]}

    def put_record(self, DeliveryStreamName, Record):
        target = self.inference if DeliveryStreamName.endswith("-refund-inference") else self.records
        target.append(json.loads(Record["Data"]))
        return {"RecordId": f"d{len(target)}"}


def _load_inference():
    spec = importlib.util.spec_from_file_location("m8_inference", _paths.ROOT / "day8" / "model" / "code" / "inference.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeSageMaker:
    """sagemaker-runtime invoke_endpoint, answering with the REAL model code (day8/model/code/inference.py).
    Set .score to force a score, .version to answer as another model, .error to raise instead."""
    def __init__(self):
        self._inf = _load_inference()
        self._model = self._inf.model_fn(str(_paths.ROOT / "day8" / "model"))
        self.calls, self.score, self.version, self.error = [], None, None, None

    def invoke_endpoint(self, EndpointName, ContentType, Body, Accept=None):
        self.calls.append({"endpoint": EndpointName, "body": json.loads(Body)})
        if self.error is not None:
            raise self.error
        out = self._inf.predict_fn(self._inf.input_fn(Body, ContentType), self._model)
        if self.score is not None:
            out["score"] = self.score
        if self.version is not None:
            out["model_version"] = self.version
        return {"Body": io.BytesIO(json.dumps(out).encode()), "ContentType": "application/json"}


class FakeSns:
    def __init__(self):
        self.published = []

    def publish(self, TopicArn, Message, MessageAttributes=None):
        self.published.append({"message": json.loads(Message), "attributes": MessageAttributes or {}})
        return {"MessageId": f"n{len(self.published)}"}


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[Key] = Body
        return {}


class FakeContext:
    function_name = "accelya-m8-test-refund-decider"
    memory_limit_in_mb = "512"
    invoked_function_arn = "arn:aws:lambda:us-east-1:111111111111:function:accelya-m8-test-refund-decider"
    aws_request_id = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
    remaining = 30000                                 # ms; set lower to test the deadline guard

    def get_remaining_time_in_millis(self):
        return self.remaining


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
