#!/usr/bin/env python3
"""Check schemas/cancellation-event.v1.json (Lab 2) against day6/data/schema_cases.json.

Usage (from the repo root):  python3 day6/scripts/check_schema.py [path/to/schema.json]
The SAME file is the API Gateway model (draft-04) and the consumer's validator (fastjsonschema).
Exit 0 = every case decided correctly and the schema is usable by API Gateway.
"""
import json
import sys
from pathlib import Path

import fastjsonschema

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "day6/src/consumer/schemas/cancellation-event.v1.json"
CASES = json.loads((ROOT / "day6/data/schema_cases.json").read_text())["cases"]


def main():
    try:
        schema = json.loads(SCHEMA.read_text())
    except (OSError, ValueError) as e:
        print(f"  ✗ cannot read {SCHEMA.name}: {type(e).__name__}"); print("\nschema: 0 checks pass"); return 1
    shape = [
        ("draft-04 (API Gateway models accept only draft-04)", schema.get("$schema") == "http://json-schema.org/draft-04/schema#"),
        ("fare_amount is a string with exactly 2 decimals", schema.get("properties", {}).get("fare_amount", {}).get("type") == "string"),
        ("schema_version is required", "schema_version" in schema.get("required", [])),
        ("additionalProperties is not false (1.x may add optional fields)", schema.get("additionalProperties", True) is not False),
    ]
    try:
        validate = fastjsonschema.compile(schema)
    except fastjsonschema.JsonSchemaDefinitionException as e:
        print(f"  ✗ schema does not compile: {e}"); print("\nschema: 0 checks pass"); return 1
    ok = 0
    for name, passed in shape:
        ok += passed
        print(f"  {'✓' if passed else '✗'} {name}")
    for c in CASES:
        try:
            validate(c["event"]); got = True
        except fastjsonschema.JsonSchemaValueException:
            got = False
        passed = got == c["valid"]
        ok += passed
        if not passed:
            print(f"  ✗ {c['name']}: expected {'valid' if c['valid'] else 'INVALID'}, schema says {'valid' if got else 'invalid'}")
    total = len(shape) + len(CASES)
    print(f"\nschema: {ok}/{total} checks pass ({sum(1 for c in CASES)} cases, {len(shape)} shape rules)")
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
