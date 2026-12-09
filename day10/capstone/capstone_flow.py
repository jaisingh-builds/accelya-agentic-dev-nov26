import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

import fastjsonschema
from botocore.exceptions import BotoCoreError, ClientError

from common import ROOT, RUNS, client, log, need, read_object, save, table_rows, validate_run, wait_for

sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))
from validator import classify, load_ref, load_rules

COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date",
           "fare_amount", "currency", "agency_iata"]


def ticket_row(ticket, booking, today):
    return {**{k: booking[k] for k in ("pnr", "airline_code", "fare_class", "od_pair", "fare_amount", "currency")},
            "ticket_number": ticket, "issue_date": today.isoformat(), "agency_iata": "12345678"}


def make_plan(run, used, today):
    from decimal import Decimal

    validate_run(run)
    bookings = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text(encoding="utf-8"))["bookings"]
    used_pnrs = {bookings[t]["pnr"] for t in used if t in bookings}
    free = [(t, b) for t, b in bookings.items() if b["airline_code"] == "AI" and t not in used
            and b["pnr"] not in used_pnrs and date.fromisoformat(b["journey_date"]) > today + timedelta(days=1)]
    file_rules, rules, _ = load_rules(ROOT / "day4/src/processor/rules/validation_rules.json")
    ref, _ = load_ref(ROOT / "day4/src/processor/rules/ref")
    _, candidates = classify(today, COLUMNS, [ticket_row(t, b, today) for t, b in free], file_rules, rules, ref)
    free = [tb for tb, result in zip(free, candidates) if result["route"] == "validated"]
    free.sort(key=lambda tb: (Decimal(tb[1]["fare_amount"]), tb[0]))
    high = [tb for tb in free if Decimal(tb[1]["fare_amount"]) >= Decimal("50000")]
    if not high:
        raise RuntimeError("no_high_value_booking")
    chosen, seen = [high[-1]], {high[-1][1]["pnr"]}
    for ticket, booking in free:
        if booking["pnr"] not in seen:
            chosen.append((ticket, booking))
            seen.add(booking["pnr"])
        if len(chosen) == 6:
            break
    if len(chosen) != 6:
        raise RuntimeError("insufficient_fresh_bookings")
    rows, events = [], []
    schema = json.loads((ROOT / "day8/src/decider/schemas/cancellation-event.v1.json").read_text(encoding="utf-8"))
    validate = fastjsonschema.compile(schema)
    for ticket, booking in chosen:
        rows.append(ticket_row(ticket, booking, today))
        event = {**booking, "ticket_number": ticket, "event_type": "cancellation", "schema_version": "1.0",
                 "event_id": "evt-" + hashlib.sha256(f"{run}:{ticket}".encode()).hexdigest()[:24],
                 "departure_status": "scheduled", "no_show_flag": False,
                 "cancellation_timestamp": today.isoformat() + "T12:00:00Z"}
        validate(event)
        events.append(event)
    file_result, results = classify(today, COLUMNS, rows, file_rules, rules, ref)
    if file_result["route"] != "accepted" or any(r["route"] != "validated" for r in results):
        raise RuntimeError("batch_validation_failed")
    filename = f"ticket_issue_AI_{today.isoformat()}_{run}.csv"
    return {"run": run, "business_date": today.isoformat(), "filename": filename,
            "validated_key": f"validated/business_date={today.isoformat()}/{filename}",
            "rows": rows, "events": events}


def check_manifest(manifest):
    if not (manifest.get("file_route") == "accepted" and manifest.get("balanced") is True
            and manifest.get("rows_in") == 6 and manifest.get("validated", 0) + manifest.get("flagged", 0) == 6
            and manifest.get("duplicates", 0) == 0 and not any(manifest.get("quarantined", {}).values())):
        raise RuntimeError("manifest_not_six_validated")


def check_task(task):
    enrich = [c for c in task.get("containers", []) if c.get("name") == "enrich"]
    if len(enrich) != 1 or enrich[0].get("exitCode") != 0:
        raise RuntimeError("enrich_task_failed")


def execute(run):
    need("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "EP", "API", "KEY", "TICKETS", "IDEM", "L")
    plan_path = RUNS / f"{run}.json"
    if plan_path.exists():
        raise RuntimeError("run_already_started_use_new_id")
    s3, ecs, ddb = client("s3"), client("ecs"), client("dynamodb")
    used = {r["ticket_number"]["S"] for r in table_rows(ddb, os.environ["TICKETS"])}
    plan = make_plan(run, used, datetime.now(timezone.utc).date())
    plan.update(status="planned", sent_event_ids=[])
    save(plan_path, plan)
    csv_body = io.StringIO(newline="")
    writer = csv.DictWriter(csv_body, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(plan["rows"])
    s3.put_object(Bucket=os.environ["B4"], Key="raw/" + plan["filename"], Body=csv_body.getvalue().encode(),
                  ContentType="text/csv", Metadata={"correlation-id": f"{run}-batch"})
    log("batch.uploaded", run, "capstone->s3", record_count=6)
    manifest_key = f"manifests/business_date={plan['business_date']}/{plan['filename']}.manifest.json"

    def manifest_ready():
        try:
            return json.loads(read_object(s3, os.environ["B4"], manifest_key))
        except s3.exceptions.NoSuchKey:
            return None

    manifest = wait_for(manifest_ready, 300)
    check_manifest(manifest)
    s3.copy_object(Bucket=os.environ["B5"], Key=plan["validated_key"],
                   CopySource={"Bucket": os.environ["B4"], "Key": plan["validated_key"]})
    log("batch.copied", run, "s3->s3", record_count=6)
    response = ecs.run_task(cluster=os.environ["CL5"], taskDefinition=os.environ["TD5"], launchType="FARGATE",
                            clientToken=hashlib.sha256(run.encode()).hexdigest(),
                            networkConfiguration={"awsvpcConfiguration": {"subnets": [os.environ["SUBNET5"]],
                                                  "securityGroups": [os.environ["SG5"]], "assignPublicIp": "ENABLED"}},
                            overrides={"containerOverrides": [{"name": "enrich", "environment": [
                                {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if response.get("failures") or len(response.get("tasks", [])) != 1:
        raise RuntimeError("task_placement_failed")
    task_arn = response["tasks"][0]["taskArn"]
    plan["task_id"] = task_arn.rsplit("/", 1)[-1]
    save(plan_path, plan)
    ecs.get_waiter("tasks_stopped").wait(cluster=os.environ["CL5"], tasks=[task_arn],
                                         WaiterConfig={"Delay": 10, "MaxAttempts": 90})
    result = ecs.describe_tasks(cluster=os.environ["CL5"], tasks=[task_arn])
    if result.get("failures") or len(result.get("tasks", [])) != 1:
        raise RuntimeError("task_not_found")
    check_task(result["tasks"][0])
    log("enrich.finished", run, "capstone->ecs")
    subprocess.run([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"],
                   check=True, timeout=300, capture_output=True)
    log("warmup.completed", run, "capstone->sagemaker")
    for event in plan["events"]:
        request = urllib.request.Request(os.environ["API"], data=json.dumps(event).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "x-api-key": os.environ["KEY"],
                                                  "X-Correlation-Id": f"{run}-{event['pnr']}"})
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status != 200:
                raise RuntimeError("cancellation_http_failed")
        plan["sent_event_ids"].append(event["event_id"])
        save(plan_path, plan)
        log("cancellation.sent", run, "capstone->api", event_id=event["event_id"])
    plan["status"] = "sent_pending_live_verification"
    save(plan_path, plan)
    log("flow.sent", run, record_count=6)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, type=validate_run)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.dry_run:
            plan = make_plan(args.run, set(), date.today())
            log("flow.plan_validated", args.run, record_count=len(plan["events"]))
        else:
            execute(args.run)
        return 0
    except (BotoCoreError, ClientError, ValueError, RuntimeError, TimeoutError, OSError,
            subprocess.SubprocessError, fastjsonschema.JsonSchemaException) as exc:
        log("flow.failed", args.run, level="ERROR", error_type=type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
