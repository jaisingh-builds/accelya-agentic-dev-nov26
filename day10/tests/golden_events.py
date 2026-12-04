"""The golden event stream for the determinism test (reference architecture §9): one ordered list of SQS records
covering the §5 rows the decider can reach without AWS. Built from the decider's own reference data, so it is the
same on every machine. Order matters: it is part of the input."""
import json

from fakes import event_body, event_dict, sqs_record, ticket_of

FLEX = ticket_of("Y", below=40000)
FLEX2 = ticket_of("B", below=40000)
SAVER = ticket_of("K")
BIG = ticket_of("J", at_least=55000)


def stream():
    bad = event_dict(FLEX2, n=5)
    bad["fare_amount"] = 8450.0                                    # a float where the schema wants a string
    changed = dict(event_dict(FLEX), fare_amount="1.00")          # same event_id, different payload
    items = [
        ("flex approve",        event_body(FLEX)),
        ("saver approve",       event_body(SAVER, n=1)),
        ("second cancellation", event_body(SAVER, n=2)),
        ("newer first",         event_body(FLEX2, n=3)),
        ("late older",          event_body(FLEX2, n=2)),
        ("high value",          event_body(BIG)),
        ("redelivery",          event_body(FLEX)),
        ("conflict",            json.dumps(changed)),
        ("schema invalid",      json.dumps(bad)),
    ]
    return [(name, sqs_record(body, mid=f"g-{i:02d}", cid=f"golden-{i:02d}")) for i, (name, body) in enumerate(items, 1)]
