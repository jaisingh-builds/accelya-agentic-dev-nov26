import unittest

from capture_evidence import redact


class EvidenceRedactionTests(unittest.TestCase):
    def test_account_removed_from_arn_and_bucket(self):
        account = "1" * 12
        text = f"arn:aws:lambda:us-east-1:{account}:function:accelya-m8-chandra-decider bucket-{account}"
        self.assertNotIn(account, redact(text))
        self.assertEqual(redact(text).count("<account-redacted>"), 2)

    def test_ticket_number_preserved(self):
        self.assertEqual(redact("ticket_number=098-7700000186"), "ticket_number=098-7700000186")

    def test_access_key_removed(self):
        key = "AKIA" + "A" * 16
        self.assertNotIn(key, redact("access=" + key))

    def test_credentials_removed_from_assignments_and_json(self):
        for text in ('AWS_SECRET_ACCESS_KEY=secret-for-test', 'x-api-key: secret-for-test',
                     '{"aws_session_token": "secret-for-test"}', '{"api_key":"secret-for-test"}'):
            with self.subTest(text=text):
                self.assertNotIn("secret-for-test", redact(text))

    def test_ansi_removed(self):
        self.assertEqual(redact("\x1b[31mFAILED\x1b[0m"), "FAILED")


if __name__ == "__main__":
    unittest.main()
