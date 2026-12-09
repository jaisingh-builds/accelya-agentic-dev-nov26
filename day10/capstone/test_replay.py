"""Fingerprint tests for replay.py (backlog #11, peer review akhil row 2).

    python3 day10/capstone/test_replay.py

The 'unchanged' proof must see a change inside an object, not just a new or resized object.
"""
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay  # noqa: E402


class FakeS3:
    """list_objects_v2 paginator + get_object over an in-memory {key: bytes}; ETag is deliberately constant."""

    def __init__(self, objects):
        self.objects = objects

    def get_paginator(self, _name):
        fake = self

        class Pages:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": k, "Size": len(v), "ETag": '"same"'}
                                    for k, v in sorted(fake.objects.items()) if k.startswith(Prefix)]}
        return Pages()

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}


class FakeDynamo:
    def __init__(self, pages):
        self.pages = pages

    def scan(self, TableName, ConsistentRead, ExclusiveStartKey=None):
        i = ExclusiveStartKey["i"] if ExclusiveStartKey else 0
        page = {"Items": self.pages[i]}
        if i + 1 < len(self.pages):
            page["LastEvaluatedKey"] = {"i": i + 1}
        return page


class PrefixFingerprint(unittest.TestCase):
    def fp(self, objects):
        return replay.prefix_fingerprint(FakeS3(objects), "b", "decisions/")

    def test_identical_objects_give_the_same_fingerprint(self):
        objs = {"decisions/a.gz": b'{"decision":"APPROVE"}'}
        self.assertEqual(self.fp(objs), self.fp(dict(objs)))

    def test_same_key_same_size_different_bytes_changes_it(self):
        before = self.fp({"decisions/a.gz": b'{"decision":"APPROVE"}'})
        after = self.fp({"decisions/a.gz": b'{"decision":"REJECTX"}'})   # same length, same (fake) ETag
        self.assertNotEqual(before["sha256"], after["sha256"])

    def test_a_new_decision_file_changes_it(self):
        before = self.fp({"decisions/a.gz": b"x"})
        after = self.fp({"decisions/a.gz": b"x", "decisions/b.gz": b"y"})
        self.assertEqual((before["count"], after["count"]), (1, 2))
        self.assertNotEqual(before["sha256"], after["sha256"])

    def test_other_prefixes_are_ignored(self):
        self.assertEqual(self.fp({"decisions/a.gz": b"x"}), self.fp({"decisions/a.gz": b"x", "archive/z.gz": b"q"}))


class TableFingerprint(unittest.TestCase):
    def test_reads_every_page_and_sees_one_changed_attribute(self):
        item = {"event_id": {"S": "evt-1"}, "emitted": {"BOOL": True}}
        two_pages = [[item], [{"event_id": {"S": "evt-2"}, "emitted": {"BOOL": True}}]]
        before = replay.table_fingerprint(FakeDynamo(two_pages), "t")
        self.assertEqual(before["count"], 2)
        flipped = [[dict(item, emitted={"BOOL": False})], two_pages[1]]
        self.assertNotEqual(before["sha256"], replay.table_fingerprint(FakeDynamo(flipped), "t")["sha256"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
