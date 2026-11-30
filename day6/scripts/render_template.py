#!/usr/bin/env python3
"""Inline the event schema into the API Gateway model: ONE schema file serves API Gateway and the consumer.

Usage (from day6/):  python3 scripts/render_template.py      -> writes template.rendered.yaml (git-ignored)
"""
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MARK = "      Schema: {}    # RENDERED"


def main():
    schema = json.loads((HERE / "src/consumer/schemas/cancellation-event.v1.json").read_text())
    src = (HERE / "template.yaml").read_text()
    lines = [l for l in src.splitlines() if l.startswith(MARK)]
    if len(lines) != 1:
        print("template.yaml: the schema marker line is missing or duplicated"); return 1
    out = src.replace(lines[0], "      Schema: " + json.dumps(schema, separators=(",", ":")))
    # API Gateway serves a Deployment snapshot: a changed model is NOT live until a new Deployment exists.
    # A content hash in the logical id makes CloudFormation create one whenever the schema or template changes.
    tag = hashlib.sha256(out.encode()).hexdigest()[:8]
    out = re.sub(r"\bApiDeployment\b", f"ApiDeployment{tag}", out)
    (HERE / "template.rendered.yaml").write_text(out)
    print(f"template.rendered.yaml: API model = schemas/cancellation-event.v1.json "
          f"({len(schema.get('required', []))} required fields), deployment {tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
