"""DynamoDB: the idempotency record (step 5b/5h) and the ticket state (5d/5f). Provided, not a lab task.

Two tables (reference doc §5, hop 5):
  refund-idempotency  pk event_id       {payload_sha256, record (the decision, JSON), emitted, expires_at (TTL)}
  ticket-state        pk ticket_number  {state, version, last_event_ts, last_event_id}

commit() is ONE TransactWriteItems: the idempotency Put (only if the event_id is new) and the ticket Update
(only if the version is still the one we read). Both happen or neither does. If either condition fails, the
caller goes back to step 5b: another delivery of the same event, or a newer event for the same ticket, got there first.
"""
import json
import time

from botocore.exceptions import ClientError

TTL_DAYS = 90          # the recovery replay horizon (reference doc, hop 5 settings)


class CommitConflict(Exception):
    """A condition failed inside the transaction: re-read and decide again."""


class Store:
    def __init__(self, ddb, idempotency_table, ticket_table):
        self.ddb = ddb
        self.idem = idempotency_table
        self.tickets = ticket_table

    # ---- 5b ----
    def get_idempotency(self, event_id):
        item = self.ddb.get_item(TableName=self.idem, Key={"event_id": {"S": event_id}}, ConsistentRead=True).get("Item")
        if not item:
            return None
        return {"payload_sha256": item["payload_sha256"]["S"], "record": json.loads(item["record"]["S"]),
                "emitted": item.get("emitted", {}).get("BOOL", False)}

    # ---- 5d ----
    def get_ticket(self, ticket_number):
        item = self.ddb.get_item(TableName=self.tickets, Key={"ticket_number": {"S": ticket_number}},
                                 ConsistentRead=True).get("Item")
        if not item:
            return {"state": "NONE", "version": 0, "last_event_ts": None, "last_event_id": None}
        return {"state": item["state"]["S"], "version": int(item["version"]["N"]),
                "last_event_ts": item.get("last_event_ts", {}).get("S"), "last_event_id": item.get("last_event_id", {}).get("S")}

    # ---- 5f ----
    def commit(self, event_id, payload_sha256, record, ticket_number, read_version, new_state, event_ts, advance):
        """advance=False (R-STALE): the ticket must not move, but we still check nobody changed it since our read."""
        idem_put = {"Put": {
            "TableName": self.idem,
            "Item": {"event_id": {"S": event_id}, "payload_sha256": {"S": payload_sha256},
                     "record": {"S": json.dumps(record, sort_keys=True)}, "emitted": {"BOOL": False},
                     "expires_at": {"N": str(int(time.time()) + TTL_DAYS * 86400)}},
            "ConditionExpression": "attribute_not_exists(event_id)"}}
        key = {"ticket_number": {"S": ticket_number}}
        if read_version == 0:
            cond, values = "attribute_not_exists(ticket_number)", {}
        else:
            cond, values = "version = :read", {":read": {"N": str(read_version)}}
        if advance:
            values.update({":state": {"S": new_state}, ":next": {"N": str(read_version + 1)},
                           ":ts": {"S": event_ts}, ":eid": {"S": event_id}})
            ticket_op = {"Update": {"TableName": self.tickets, "Key": key, "ConditionExpression": cond,
                                    "UpdateExpression": "SET #s = :state, version = :next, last_event_ts = :ts, last_event_id = :eid",
                                    "ExpressionAttributeNames": {"#s": "state"}, "ExpressionAttributeValues": values}}
        else:
            ticket_op = {"ConditionCheck": {"TableName": self.tickets, "Key": key, "ConditionExpression": cond}}
            if values:
                ticket_op["ConditionCheck"]["ExpressionAttributeValues"] = values
        try:
            self.ddb.transact_write_items(TransactItems=[idem_put, ticket_op])
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                raise CommitConflict(event_id) from None
            raise

    # ---- 5h ----
    def mark_emitted(self, event_id):
        self.ddb.update_item(TableName=self.idem, Key={"event_id": {"S": event_id}},
                             UpdateExpression="SET emitted = :t", ExpressionAttributeValues={":t": {"BOOL": True}})
