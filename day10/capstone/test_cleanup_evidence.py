import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / 'day10/capstone/artifacts/cleanup-akhil'


class CleanupEvidenceTests(unittest.TestCase):
    def test_checksums_and_source_match(self):
        manifest = json.loads((FOLDER / 'MANIFEST.json').read_text())
        self.assertEqual(manifest['status'], 'VERIFIED_ABSENT')
        self.assertEqual(len(manifest['files']), 5)
        for name, digest in manifest['files'].items():
            self.assertEqual(hashlib.sha256((FOLDER / name).read_bytes()).hexdigest(), digest, name)
        source = ROOT / 'day10/capstone/verify_cleanup.py'
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), manifest['source_sha256'])

    def test_before_inventory_tracks_generated_model_names(self):
        before = json.loads((FOLDER / 'before.json').read_text())
        self.assertEqual(len(before['resources']['active_stacks']), 4)
        self.assertTrue(before['resources']['endpoint_configs'])
        self.assertTrue(before['resources']['models'])
        self.assertEqual(before['resources']['models'], before['linked_sagemaker']['models'])

    def test_after_inventory_is_empty_without_api_errors(self):
        after = json.loads((FOLDER / 'after.json').read_text())
        self.assertEqual(after['region'], 'us-east-1')
        self.assertTrue(after['account_matches_expected'])
        self.assertTrue(after['verified_absent'])
        self.assertEqual(after['errors'], {})
        self.assertTrue(all(not names for names in after['resources'].values()))

    def test_evidence_contains_no_account_or_access_key_identifiers(self):
        for path in FOLDER.iterdir():
            self.assertIsNone(re.search(r'\b[0-9]{12}\b|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b', path.read_text()), path.name)


if __name__ == '__main__':
    unittest.main()
