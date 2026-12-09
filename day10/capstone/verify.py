import argparse
import json
import os
import re
import sys
from decimal import Decimal

from capstone_flow import ROOT, wait_for

sys.path.insert(0, str(ROOT / 'day5/scripts'))
from athena import run


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--phase', choices=['before', 'after'], default='before')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.run):
        parser.error('Invalid run identifier')
    folder = ROOT / 'day10/runs' / args.run
    expected = set(json.loads((folder / 'flow.json').read_text())['event_ids'])
    results = {}

    def execute(path):
        query, rows = run(path.read_text().replace('{run}', args.run), os.environ['WG10'], os.environ['DB10'])
        if query['Status']['State'] != 'SUCCEEDED':
            raise RuntimeError(f'Athena query failed: {path.name}; query {query["QueryExecutionId"]}')
        records = [dict(zip(rows[0], row)) for row in rows[1:]] if rows else []
        results[path.name] = {'query_id': query['QueryExecutionId'], 'scanned_bytes': query['Statistics'].get('DataScannedInBytes', 0), 'rows': records}
        return records

    paths = sorted((ROOT / 'day10/capstone/sql').glob('*.sql'))

    def ready():
        rows = execute(paths[0])
        return rows if {r['event_id'] for r in rows} == expected and all(r['status'] == 'OK' for r in rows) else None

    wait_for(ready, seconds=900)
    for path in paths[1:]:
        execute(path)
    if results['12_over_refund.sql']['rows']:
        raise AssertionError('Over-refund or missing curated ticket detected')
    settlement = results['13_projected_settlement.sql']['rows']
    if len(settlement) != 6 or any(r['status'] in ('UNDECIDED', 'DATA_ERROR') for r in settlement):
        raise AssertionError('Settlement must contain six valid decided tickets')
    if len({(r['ticket_number'], r['currency']) for r in settlement}) != 6:
        raise AssertionError('Settlement duplicated an issued ticket')
    for total in results['14_settlement_totals.sql']['rows']:
        rows = [r for r in settlement if r['currency'] == total['currency']]
        if int(total['data_errors']) or int(total['tickets']) != len(rows):
            raise AssertionError('Settlement totals contain invalid or duplicated tickets')
        for field, source in [('gross', 'fare_amount'), ('approved_refunds', 'approved_refund'), ('projected_net', 'projected_net')]:
            if Decimal(total[field]) != sum((Decimal(r[source]) for r in rows), Decimal('0.00')):
                raise AssertionError('Settlement totals differ from the per-ticket rows')
    for r in settlement:
        if Decimal(r['fare_amount']) - Decimal(r['approved_refund']) != Decimal(r['projected_net']):
            raise AssertionError('Settlement arithmetic differs')
    if not results['15_open_reviews.sql']['rows']:
        raise AssertionError('Expected at least one open review')
    (folder / f'queries-{args.phase}.json').write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))
    print('VERIFIED: six event IDs OK, zero over-refunds, six settlement rows, open reviews retained')


if __name__ == '__main__':
    main()
