"""The event contract: one JSON Schema file (schemas/cancellation-event.v1.json), the same file API Gateway uses.

validate(body) answers 'is this a well-formed cancellation event?'  ->  (event or None, error_code or None)
A malformed event is a DATA problem: the caller logs it and moves on (retrying won't fix it).
An unsupported schema_version is a DEPLOYMENT problem: the caller raises, so the message is retried and,
if nothing changes, lands on the DLQ to be redriven after the fix.
"""
import json

import fastjsonschema


class UnsupportedSchemaVersion(Exception):
    """The event is valid v1.x, but this consumer is configured not to process that minor version."""


def load_validator(schema_path):
    return fastjsonschema.compile(json.loads(schema_path.read_text()))


def validate(body, validator):
    try:
        event = json.loads(body)
    except ValueError:
        return None, "not_json"
    if not isinstance(event, dict):
        return None, "not_object"
    try:
        validator(event)
    except fastjsonschema.JsonSchemaValueException:
        return None, "schema"
    return event, None


def check_version(event, accepted):
    if event["schema_version"] not in accepted:
        raise UnsupportedSchemaVersion(event["schema_version"])
