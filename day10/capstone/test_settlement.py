import json
import os
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'day5/scripts'))
from athena import run

RUN = 'akhil-regression'
SQL = ROOT / 'day10/capstone/sql'


def literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def fixture():
    tickets = [('AAAA01', '098-0000000001', 'INR', '100.00'),
               ('AAAA02', '098-0000000002', 'INR', '200.00'),
               ('AAAA03', '098-0000000003', 'INR', '300.00'),
               ('AAAA04', '098-0000000004', 'INR', '400.00'),
               ('AAAA05', '098-0000000005', 'INR', '500.00'),
               ('AAAA06', '098-0000000006', 'INR', '600.00'),
               ('AAAA07', '098-0000000007', 'INR', '700.00'),
               ('AAAA08', '098-0000000008', 'USD', '80.00')]
    decisions = []

    def add(ticket, event, verdict, rule, amount, day, decision_id=None):
        pnr, number, currency, _ = tickets[ticket - 1]
        decisions.append((decision_id or event, event, RUN + '-' + pnr, pnr, number, currency,
                          f'2026-12-{day:02d}T12:00:00Z', verdict, rule, amount))

    add(1, 'evt-01', 'APPROVE', 'R-SAVER', '75.00', 10)
    add(1, 'evt-01', 'APPROVE', 'R-SAVER', '75.00', 10)
    add(1, 'evt-02', 'REJECT', 'R-DUPREFUND', '0.00', 11)
    add(1, 'evt-01', 'MANUAL_REVIEW', 'R-CONFLICT', '0.00', 12, 'evt-01-conflict-1234')
    add(2, 'evt-03', 'MANUAL_REVIEW', 'R-HIGHVALUE', '200.00', 10)
    add(2, 'evt-04', 'APPROVE', 'R-REVIEWED', '150.00', 11)
    add(2, 'evt-05', 'REJECT', 'R-STALE', '0.00', 12)
    add(3, 'evt-06', 'MANUAL_REVIEW', 'R-RISK', '225.00', 10)
    add(3, 'evt-07', 'MANUAL_REVIEW', 'R-DUPPENDING', '0.00', 11)
    add(4, 'evt-08', 'APPROVE', 'R-FLEX', '400.00', 10)
    add(4, 'evt-08', 'APPROVE', 'R-FLEX', '300.00', 10)
    add(6, 'evt-09', 'MANUAL_REVIEW', 'R-RISK', '450.00', 10)
    add(6, 'evt-10', 'REJECT', 'R-REVIEWED', '0.00', 10)
    add(7, 'evt-11', 'APPROVE', 'R-FLEX', 'invalid', 10)
    add(8, 'evt-12', 'APPROVE', 'R-SAVER', '60.00', 10)
    ticket_rows = ',\n'.join('(' + ','.join(map(literal, row)) + ')' for row in tickets)
    decision_rows = ',\n'.join('(' + ','.join(map(literal, row)) + ')' for row in decisions)
    return f"""WITH curated_tickets AS (
        SELECT pnr, ticket_number, currency, cast(fare AS decimal(12,2)) fare_amount,
               'validated/{RUN}.csv' source_key
        FROM (VALUES {ticket_rows}) AS v(pnr, ticket_number, currency, fare)
    ), decisions AS (
        SELECT * FROM (VALUES {decision_rows}) AS v(decision_id,event_id,correlation_id,pnr,ticket_number,
                       currency,cancellation_timestamp,decision,refund_rule_id,refund_amount)
    ), """


class SettlementTests(unittest.TestCase):
    results = {}

    @classmethod
    def setUpClass(cls):
        for name in ('13_projected_settlement.sql', '14_settlement_totals.sql', '15_open_reviews.sql'):
            ref = os.environ.get('SETTLEMENT_SQL_REF')
            source = subprocess.check_output(['git', 'show', f'{ref}:day10/capstone/sql/{name}'], text=True) if ref else (SQL / name).read_text()
            sql = source.strip().rstrip(';')
            body = sql[5:] if sql.upper().startswith('WITH ') else 'regression_output AS (' + sql + ') SELECT * FROM regression_output'
            query, rows = run(fixture() + body.replace('{run}', RUN), os.environ['WG10'], os.environ['DB10'])
            if query['Status']['State'] != 'SUCCEEDED':
                raise AssertionError(query['Status'].get('StateChangeReason', query['Status']['State']))
            cls.results[name] = {'query_id': query['QueryExecutionId'], 'rows': [dict(zip(rows[0], r)) for r in rows[1:]]}
        print(json.dumps(cls.results, indent=2), flush=True)
        target = ROOT / 'day10/runs/settlement-regression.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(cls.results, indent=2))

    def ticket(self, number):
        rows = [r for r in self.results['13_projected_settlement.sql']['rows'] if r['ticket_number'] == f'098-{number:010d}']
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_common_settlement_logic_does_not_drift(self):
        if os.environ.get('SETTLEMENT_SQL_REF'):
            self.skipTest('Baseline SQL predates common settlement CTEs')
        sources = [(SQL / name).read_text() for name in self.results]
        self.assertEqual(len({source.split('\nSELECT ')[0] for source in sources}), 1)

    def test_one_row_per_issued_ticket(self):
        self.assertEqual(len(self.results['13_projected_settlement.sql']['rows']), 8)

    def test_duplicate_rejection_does_not_erase_approved_refund(self):
        row = self.ticket(1)
        self.assertEqual(Decimal(row['approved_refund']), Decimal('75'))
        self.assertEqual(Decimal(row['projected_net']), Decimal('25'))
        self.assertEqual(row['decision'], 'APPROVE')

    def test_resolved_review_and_stale_arrival(self):
        row = self.ticket(2)
        self.assertEqual(row['decision'], 'APPROVE')
        self.assertEqual(Decimal(row['approved_refund']), Decimal('150'))
        self.assertEqual(row['status'], 'DECIDED')

    def test_pending_duplicate_retains_original_review(self):
        row = self.ticket(3)
        self.assertEqual(row['status'], 'OPEN_REVIEW')
        self.assertEqual(row['refund_rule_id'], 'R-RISK')

    def test_conflicting_copies_are_not_arbitrarily_selected(self):
        self.assertEqual(self.ticket(4)['status'], 'DATA_ERROR')
        self.assertEqual(self.ticket(4)['projected_net'], '')

    def test_missing_decision_is_visible(self):
        self.assertEqual(self.ticket(5)['status'], 'UNDECIDED')

    def test_timestamp_tie_uses_event_identity(self):
        self.assertEqual(self.ticket(6)['decision'], 'REJECT')
        self.assertEqual(self.ticket(6)['status'], 'DECIDED')

    def test_invalid_amount_is_visible(self):
        self.assertEqual(self.ticket(7)['status'], 'DATA_ERROR')

    def test_currency_totals_fail_closed(self):
        rows = {r['currency']: r for r in self.results['14_settlement_totals.sql']['rows']}
        self.assertEqual(rows['INR']['tickets'], '7')
        self.assertEqual(Decimal(rows['INR']['gross']), Decimal('2800'))
        self.assertEqual(rows['INR']['data_errors'], '2')
        self.assertEqual(rows['INR']['projected_net'], '')
        self.assertEqual(rows['USD']['tickets'], '1')
        self.assertEqual(Decimal(rows['USD']['projected_net']), Decimal('20'))

    def test_open_reviews_excludes_closed_and_conflicting_records(self):
        rows = self.results['15_open_reviews.sql']['rows']
        self.assertEqual([r['ticket_number'] for r in rows], ['098-0000000003'])


if __name__ == '__main__':
    unittest.main()
