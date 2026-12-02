"""Pinned reference data: refund rules (Day 2), booking records and the high-value policy.

Each file's sha256 is a decision pin (reference doc step 5e): a decision record says exactly which rules and
which reference data produced it, so a replay (Module 10) can prove it would decide the same way.
"""
import hashlib
import json
from dataclasses import dataclass


class BookingNotFound(Exception):
    """The ticket isn't in the booking reference. Retryable: in production the PSS sync may simply be late.
    If five attempts don't find it, the message goes to the DLQ and a human looks (runbook H4)."""


@dataclass(frozen=True)
class RefData:
    rules: dict
    bookings: dict
    policy: dict
    rules_sha256: str
    ref_data_sha256: str

    def booking(self, ticket_number):
        b = self.bookings.get(ticket_number)
        if b is None:
            raise BookingNotFound(ticket_number)
        return b


def _sha(*blobs):
    h = hashlib.sha256()
    for b in blobs:
        h.update(b)
    return h.hexdigest()


def load_ref(ref_dir):
    rules_b = (ref_dir / "refund_rules.json").read_bytes()
    bookings_b = (ref_dir / "bookings.json").read_bytes()
    policy_b = (ref_dir / "policy.json").read_bytes()
    return RefData(rules=json.loads(rules_b), bookings=json.loads(bookings_b)["bookings"], policy=json.loads(policy_b),
                   rules_sha256=_sha(rules_b), ref_data_sha256=_sha(bookings_b, policy_b))
