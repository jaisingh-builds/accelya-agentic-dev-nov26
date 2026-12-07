#!/usr/bin/env python3
"""Day 10 Capstone — Collect ALL evidence artifacts in one shot.

Runs every evidence command in order and writes output to
day10/capstone/artifacts/<run_id>/ so you have a local record.

Usage:
    python3 day10/capstone/collect_artifacts.py --run <id>-d10-001

Output files:
    01_trace_full.txt          insights.py full run trace
    02_trace_pnr_WK3DEG.txt   insights.py one PNR trace
    03_q11_all_decided.txt    SQL 11 output
    04_q12_over_refunds.txt   SQL 12 output (expect 0 rows)
    05_q13_settlement_pnr.txt SQL 13 per-ticket settlement
    06_q14_settlement_total.txt SQL 14 totals
    07_q15_open_reviews.txt   SQL 15 MANUAL_REVIEW list
    08_dlq_counts.txt         DLQ queue attributes
    09_alarms.txt             alarms.py output
    10_inbox.txt              inbox.py MANUAL_REVIEW items
    11_determinism.txt        run_tests.py determinism result
    12_replay.txt             replay.py full output
    MANIFEST.json             summary with timestamps
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run_cmd(label: str, cmd: list, out_file: Path, run_id: str) -> bool:
    print(f"\n  [{label}] Running: {' '.join(str(c) for c in cmd)}")
    env = os.environ.copy()
    result = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300)
    combined = result.stdout
    if result.stderr.strip():
        combined += "\n--- stderr ---\n" + result.stderr
    out_file.write_text(combined, encoding="utf-8")
    status = "OK" if result.returncode == 0 else f"EXIT {result.returncode}"
    print(f"         → {out_file.name}  [{status}]  {len(combined)} chars")
    # Print first 10 lines of output for immediate visibility
    for line in combined.splitlines()[:10]:
        print(f"           {line}")
    if len(combined.splitlines()) > 10:
        print(f"           ... ({len(combined.splitlines())} lines total)")
    return result.returncode == 0


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True,
                    help="Run id e.g. ganesh-d10-001")
    ap.add_argument("--pnr", default="WK3DEG",
                    help="PNR to trace for R2 (default: WK3DEG = MANUAL_REVIEW ticket)")
    args = ap.parse_args()
    run_id = args.run
    pnr    = args.pnr

    out_dir = ROOT / "day10" / "capstone" / "artifacts" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"\nCollecting artifacts for run '{run_id}' → {out_dir}")

    # Prefer the project venv: it has fastjsonschema/pyarrow that run_tests needs.
    venv_py = ROOT / ".venv" / "Scripts" / "python.exe"   # Windows
    if not venv_py.exists():
        venv_py = ROOT / ".venv" / "bin" / "python"        # macOS/Linux
    py = str(venv_py) if venv_py.exists() else sys.executable
    inbox_url = os.environ.get("INBOX", "")

    manifest = {"run_id": run_id, "ts": datetime.now(timezone.utc).isoformat(),
                "files": {}, "pnr_traced": pnr}

    tasks = [
        # (label, out_filename, cmd)
        ("01 trace-full",
         "01_trace_full.txt",
         [py, str(ROOT / "day9/scripts/insights.py"), "trace", "30",
          "--run", run_id]),

        ("02 trace-pnr",
         f"02_trace_pnr_{pnr}.txt",
         [py, str(ROOT / "day9/scripts/insights.py"), "trace", "30",
          "--run", f"{run_id}-{pnr}"]),

        ("03 Q11 all_decided",
         "03_q11_all_decided.txt",
         [py, str(ROOT / "day10/scripts/athena10.py"),
          str(ROOT / "day10/capstone/sql/11_all_decided.sql"),
          "--run", run_id]),

        ("04 Q12 over_refunds",
         "04_q12_over_refunds.txt",
         [py, str(ROOT / "day10/scripts/athena10.py"),
          str(ROOT / "day10/capstone/sql/12_over_refunds.sql"),
          "--run", run_id]),

        ("05 Q13 settlement_pnr",
         "05_q13_settlement_pnr.txt",
         [py, str(ROOT / "day10/scripts/athena10.py"),
          str(ROOT / "day10/capstone/sql/13_settlement_pnr.sql"),
          "--run", run_id]),

        ("06 Q14 settlement_total",
         "06_q14_settlement_total.txt",
         [py, str(ROOT / "day10/scripts/athena10.py"),
          str(ROOT / "day10/capstone/sql/14_settlement_total.sql"),
          "--run", run_id]),

        ("07 Q15 open_reviews",
         "07_q15_open_reviews.txt",
         [py, str(ROOT / "day10/scripts/athena10.py"),
          str(ROOT / "day10/capstone/sql/15_open_reviews.sql"),
          "--run", run_id]),

        ("08 alarms",
         "08_alarms.txt",
         [py, str(ROOT / "day9/scripts/alarms.py")]),

        ("09 inbox HITL",
         "09_inbox.txt",
         [py, str(ROOT / "day8/scripts/inbox.py"), inbox_url] if inbox_url
         else [py, str(ROOT / "day8/scripts/inbox.py")]),

        ("10 determinism",
         "10_determinism.txt",
         [py, str(ROOT / "day10/tests/run_tests.py")]),
    ]

    # DLQ check via queues.sh (bash script — POSIX path for Git Bash on Windows)
    dlq_url = os.environ.get("DLQ", "")
    if dlq_url:
        tasks.insert(7, (
            "DLQ count",
            "08_dlq_counts.txt",
            ["bash", (ROOT / "day9/scripts/queues.sh").as_posix()],
        ))

    print(f"  Output directory: {out_dir}")
    print(f"  Tasks to run: {len(tasks)}\n")

    results = {}
    for label, fname, cmd in tasks:
        f = out_dir / fname
        try:
            ok = run_cmd(label, cmd, f, run_id)
            results[fname] = "OK" if ok else "FAILED"
        except Exception as e:
            f.write_text(f"ERROR: {e}\n", encoding="utf-8")
            results[fname] = f"ERROR: {e}"
            print(f"         ERROR: {e}")

    manifest["files"] = results
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )

    ok_count = sum(1 for v in results.values() if v == "OK")
    print(f"""
╔══════════════════════════════════════════════════════════════════╗
║  Artifact collection complete                                    ║
╠══════════════════════════════════════════════════════════════════╣
║  Run ID   : {run_id:<52}║
║  Directory: {str(out_dir)[-52:]:<52}║
║  Files OK : {ok_count}/{len(results):<51}║
╚══════════════════════════════════════════════════════════════════╝

Files written:""")
    for fname, status in results.items():
        marker = "✓" if status == "OK" else "✗"
        print(f"  {marker}  {fname}  [{status}]")

    print(f"\n  To view: ls {out_dir}/")
    print(f"  To add to git: git add day10/capstone/artifacts/{run_id}/")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
