import argparse
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"


def redact(text):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"(?:AKIA|ASIA)[A-Z0-9]{16}", "<access-key-redacted>", text)
    text = re.sub(r"(?i)((?:[\"']?)(?:aws_secret_access_key|aws_session_token|x-api-key|secretaccesskey|sessiontoken|authorization|api_key)(?:[\"']?)\s*[=:]\s*[\"']?)[^\s,\"'}]+",
                  r"\1<credential-redacted>", text)
    return re.sub(r"(?<!\d)\d{12}(?!\d)", "<account-redacted>", text)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def capture(run, stage, command, workdir, tail_count):
    folder = RUNS / f"{run}-evidence"
    folder.mkdir(parents=True, exist_ok=True)
    log_path = folder / f"{stage}.log"
    result_path = folder / f"{stage}.result.json"
    if log_path.exists() or result_path.exists():
        raise FileExistsError("evidence_stage_already_exists_choose_new_stage")
    env = dict(os.environ, AWS_PROFILE="accelya", AWS_DEFAULT_REGION="us-east-1", AWS_REGION="us-east-1",
               AWS_PAGER="", AWS_CLI_AUTO_PROMPT="off", PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               MSYS2_ENV_CONV_EXCL="*", AWS_SDK_UA_APP_ID="AWSSkill-SageMaker")
    identity = subprocess.run(["aws", "sts", "get-caller-identity", "--profile", "accelya", "--region", "us-east-1",
                               "--query", "Account", "--output", "text"], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
    if identity.returncode:
        raise RuntimeError("aws_identity_check_failed_refresh_profile")
    account = identity.stdout.strip()
    if not re.fullmatch(r"\d{12}", account):
        raise RuntimeError("aws_identity_response_invalid")
    digest = hashlib.sha256(account.encode()).hexdigest()
    identity_path = folder / "session.json"
    if identity_path.exists():
        if json.loads(identity_path.read_text(encoding="utf-8"))["account_sha256"] != digest:
            raise RuntimeError("aws_account_changed_choose_new_run")
    else:
        with identity_path.open("x", encoding="utf-8") as record:
            json.dump({"run": run, "created_utc": utc(), "profile": "accelya", "region": "us-east-1",
                       "account_suffix": account[-4:], "account_sha256": digest}, record, indent=2)
    start = utc()
    result = {"run": run, "stage": stage, "started_utc": start, "status": "running", "log": log_path.name,
              "profile": "accelya", "region": "us-east-1", "account_suffix": account[-4:]}
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    tail = deque(maxlen=tail_count)
    print(f"START {stage} at {start}; evidence={log_path.relative_to(ROOT)}", flush=True)
    with log_path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(f"run={run}\nstage={stage}\nstarted_utc={start}\nprofile=accelya\nregion=us-east-1\naccount_suffix={account[-4:]}\n")
        output.write("command=" + redact(command) + "\n\n")
        output.flush()
        shell = shutil.which("bash")
        if shell is None:
            raise RuntimeError("bash_not_available")
        with subprocess.Popen([shell, "-o", "pipefail", "-c", command], cwd=workdir, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as process:
            for line in process.stdout:
                safe = redact(line.replace("\r", ""))
                output.write(safe)
                output.flush()
                tail.append(safe.rstrip("\n"))
            code = process.wait()
        finished = utc()
        output.write(f"\nfinished_utc={finished}\nexit_code={code}\n")
    result.update(finished_utc=finished, exit_code=code, status="PASS" if code == 0 else "FAIL")
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for line in tail:
        print(line)
    print(f"{result['status']} {stage}; exit_code={code}", flush=True)
    return code


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--command", required=True)
    parser.add_argument("--cwd", type=Path, default=ROOT)
    parser.add_argument("--tail", type=int, default=12)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,31}", args.run) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,59}", args.stage):
        parser.error("run_and_stage_must_be_short_lowercase_identifiers")
    if not args.cwd.is_dir() or not 1 <= args.tail <= 100:
        parser.error("invalid_workdir_or_tail")
    try:
        return capture(args.run, args.stage, args.command, args.cwd, args.tail)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"evidence.failed boundary=operator error_type={type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
