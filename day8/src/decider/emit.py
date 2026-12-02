"""Step 5g: the decision record to Firehose (decisions/), the notification to SNS. Plus the quarantine write (5c)
and, from Module 8, the inference record (5e) to Firehose (inference/). Provided, not a lab task.

decision_id = event_id, so a re-emitted decision is identical to the first one (Firehose and SNS are at-least-once:
downstream dedups on decision_id). The notification carries no amounts, no names and a masked PNR; the topic's
MANUAL_REVIEW subscription filters on the 'decision' message attribute.
"""
import json


def mask_pnr(pnr):
    return (pnr or "")[:2] + "****"


def notification(record):
    return {"decision": record["decision"], "refund_rule_id": record["refund_rule_id"], "event_id": record["event_id"],
            "correlation_id": record["correlation_id"], "pnr": mask_pnr(record.get("pnr"))}


class Emitter:
    def __init__(self, firehose, sns, s3, decisions_stream, topic_arn, bucket, inference_stream=None):
        self.firehose, self.sns, self.s3 = firehose, sns, s3
        self.stream, self.topic, self.bucket = decisions_stream, topic_arn, bucket
        self.inference_stream = inference_stream

    def inference(self, record):
        """Module 8: one line per model call (scored or failed): event_id, correlation_id, model_version, the FEATURES,
        score, recommendation, inference_ms. Features live here (S3, for retraining and audit), never in the logs.
        At-least-once: a commit conflict can score an event twice; readers dedup on event_id."""
        line = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
        self.firehose.put_record(DeliveryStreamName=self.inference_stream, Record={"Data": line})

    def emit(self, record):
        line = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
        self.firehose.put_record(DeliveryStreamName=self.stream, Record={"Data": line})
        self.sns.publish(TopicArn=self.topic, Message=json.dumps(notification(record)),
                         MessageAttributes={"decision": {"DataType": "String", "StringValue": record["decision"]},
                                            "refund_rule_id": {"DataType": "String", "StringValue": record["refund_rule_id"]}})

    def quarantine(self, reason, key_id, body):
        """Deterministic key: a redelivery overwrites the same object instead of adding another."""
        key = f"quarantine/{reason}/{key_id}.json"
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=body.encode(), ContentType="application/json")
        return key
