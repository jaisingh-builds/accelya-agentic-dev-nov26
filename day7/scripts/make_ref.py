#!/usr/bin/env python3
"""Regenerate the pinned reference data (synthetic). Run once by the trainer; the output is committed.

    python3 day7/scripts/make_ref.py      -> day7/src/decider/ref/bookings.json and policy.json

bookings.json is the 'booking record' of reference doc §4: the event's fare is a claim, this is the truth.
In production it is a PSS lookup; here it is a file pinned into the Lambda package (its sha256 is a decision pin).
"""
import json
import random
from pathlib import Path

REF = Path(__file__).resolve().parents[1] / "src" / "decider" / "ref"
ALNUM = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CLASSES = {"Y": (4000, 15000), "B": (4000, 15000), "M": (4000, 15000),          # FLEX
           "K": (2500, 9000), "L": (2500, 9000), "Q": (2500, 9000), "V": (2500, 9000),   # SAVER
           "J": (30000, 90000), "C": (30000, 90000), "D": (30000, 90000),            # BUSINESS
           "Z": (3000, 8000)}                                                      # in no family -> R-UNKNOWN
ODS = ["BOM-DEL", "DEL-BOM", "BLR-DEL", "DEL-BLR", "BOM-BLR", "MAA-DEL", "CCU-BOM", "HYD-DEL"]


def main():
    rnd = random.Random(7)
    bookings, seen = {}, set()
    n = 0
    while len(bookings) < 240:
        pnr = "".join(rnd.choice(ALNUM) for _ in range(6))
        if pnr in seen:
            continue
        seen.add(pnr)
        usd = rnd.random() < 0.15
        for _ in range(rnd.choice([1, 1, 2])):
            n += 1
            fc = rnd.choices(list(CLASSES), weights=[3, 2, 2, 3, 3, 2, 2, 2, 1, 1, 1])[0]
            lo, hi = CLASSES[fc]
            amount = rnd.randint(lo, hi) + rnd.choice([0, 0.5, 0.25, 0.99])
            if usd:
                amount = round(amount / 83, 2)
            bookings[f"098-77{n:08d}"] = {
                "pnr": pnr, "airline_code": "UA" if usd else "AI", "fare_class": fc,
                "fare_amount": f"{amount:.2f}", "currency": "USD" if usd else "INR",
                "od_pair": rnd.choice(ODS), "journey_date": f"2026-12-{rnd.randint(5, 28):02d}"}
    (REF / "bookings.json").write_text(json.dumps({"version": "1.0", "source": "synthetic (make_ref.py, seed 7)",
                                                   "bookings": bookings}, indent=1, sort_keys=True) + "\n")
    (REF / "policy.json").write_text(json.dumps({
        "version": "1.0",
        "high_value_threshold": {"INR": "50000.00", "USD": "600.00"},
        "note": "An APPROVE whose refund_amount >= the threshold for its currency becomes MANUAL_REVIEW R-HIGHVALUE (§5)."},
        indent=1) + "\n")
    print(f"{len(bookings)} tickets in {len(seen)} PNRs -> {REF}")


if __name__ == "__main__":
    main()
