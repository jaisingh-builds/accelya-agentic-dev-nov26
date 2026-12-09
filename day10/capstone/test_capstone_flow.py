"""Money boundary tests for capstone_flow.py's helpers (backlog #10, peer review akhil F1).

    python3 day10/capstone/test_capstone_flow.py

The helpers must agree with decide.py: Decimal, ROUND_HALF_UP to the cent, and the high-value check on the ROUNDED
refund. float gets these boundaries wrong: float("66666.66") * 75 / 100 == 49999.995, which is below 50000.
"""
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capstone_flow as cf  # noqa: E402

NOW = datetime(2026, 12, 9, 11, 0, tzinfo=timezone.utc)


def booking(fare, fare_class, currency="INR"):
    return {"airline_code": "AI", "currency": currency, "fare_amount": fare, "fare_class": fare_class,
            "journey_date": "2026-12-20", "od_pair": "DEL-BOM", "pnr": "TEST01"}


class RefundAmount(unittest.TestCase):
    def test_saver_rounds_half_up_to_the_cent(self):
        self.assertEqual(cf.refund_amount(booking("750.06", "K")), Decimal("562.55"))   # 562.545 -> 562.55

    def test_flex_is_the_full_fare(self):
        self.assertEqual(cf.refund_amount(booking("5918.99", "Y")), Decimal("5918.99"))

    def test_returns_decimal_never_float(self):
        self.assertIsInstance(cf.refund_amount(booking("4499.00", "V")), Decimal)


class HighValueBoundary(unittest.TestCase):
    def test_rounds_up_onto_the_threshold_is_high_value(self):
        b = booking("66666.66", "K")                      # 75 % = 49999.995 -> 50000.00 >= 50000.00
        self.assertEqual(cf.refund_amount(b), Decimal("50000.00"))
        self.assertEqual(cf.expected(b, NOW)[:2], ("MANUAL_REVIEW", "R-HIGHVALUE"))

    def test_one_cent_below_the_threshold_is_not_high_value(self):
        b = booking("66666.65", "K")                      # 75 % = 49999.9875 -> 49999.99 < 50000.00
        self.assertEqual(cf.refund_amount(b), Decimal("49999.99"))
        self.assertNotEqual(cf.expected(b, NOW)[1], "R-HIGHVALUE")

    def test_exactly_the_threshold_is_high_value(self):
        self.assertEqual(cf.expected(booking("50000.00", "J"), NOW)[:2], ("MANUAL_REVIEW", "R-HIGHVALUE"))

    def test_usd_uses_its_own_threshold(self):
        self.assertEqual(cf.expected(booking("600.00", "Y", "USD"), NOW)[1], "R-HIGHVALUE")
        self.assertNotEqual(cf.expected(booking("599.99", "Y", "USD"), NOW)[1], "R-HIGHVALUE")


class NoFloatMoney(unittest.TestCase):
    def test_no_float_on_money_in_the_flow(self):
        src = Path(cf.__file__).read_text()
        for money in ('float(b["fare_amount"])', 'float(POLICY["high_value_threshold"]'):
            self.assertNotIn(money, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
