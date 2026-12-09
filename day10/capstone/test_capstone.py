import gzip
import io
import json
import unittest
from unittest.mock import MagicMock, patch

from capstone_flow import scan, wait_for
from replay import archive_events


class CapstoneTests(unittest.TestCase):
    def test_scan_visits_every_page(self):
        client = MagicMock()
        client.scan.side_effect = [{'Items': [{'ticket_number': {'S': '098-7700000001'}}],
                                    'LastEvaluatedKey': {'ticket_number': {'S': '098-7700000001'}}}, {'Items': []}]
        with patch('capstone_flow.boto3.client', return_value=client):
            self.assertEqual(len(scan('tickets')), 1)
        self.assertIn('ExclusiveStartKey', client.scan.call_args_list[1].kwargs)

    def test_wait_requires_completion(self):
        self.assertEqual(wait_for(lambda: {'balanced': True}), {'balanced': True})
        with self.assertRaises(TimeoutError):
            wait_for(lambda: None, seconds=0)

    def test_archive_filters_run_and_collapses_redelivery(self):
        s3 = MagicMock()
        s3.get_paginator.return_value.paginate.return_value = [{'Contents': [{'Key': 'archive/a.gz'}]}]
        event = json.dumps({'event_id': 'evt-A', 'pnr': 'ABC123'})
        lines = [{'correlation_id': 'akhil-d10-test-ABC123', 'body': event}] * 2
        lines.append({'correlation_id': 'someone-else-ABC123', 'body': event})
        raw = gzip.compress('\n'.join(json.dumps(r) for r in lines).encode())
        s3.get_object.return_value = {'Body': io.BytesIO(raw)}
        self.assertEqual(archive_events(s3, 'bucket', 'akhil-d10-test'), {'evt-A': event})

    def test_archive_rejects_conflicting_body(self):
        s3 = MagicMock()
        s3.get_paginator.return_value.paginate.return_value = [{'Contents': [{'Key': 'archive/a'}]}]
        lines = [{'correlation_id': 'akhil-d10-test-ABC123', 'body': json.dumps({'event_id': 'evt-A', 'pnr': pnr})}
                 for pnr in ('ABC123', 'DEF456')]
        s3.get_object.return_value = {'Body': io.BytesIO('\n'.join(json.dumps(r) for r in lines).encode())}
        with self.assertRaises(ValueError):
            archive_events(s3, 'bucket', 'akhil-d10-test')


if __name__ == '__main__':
    unittest.main()
