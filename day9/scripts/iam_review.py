#!/usr/bin/env python3
"""Lab 4: review every IAM role YOUR estate created (stacks m4, m5, m8) against least privilege. Read-only.

    python3 day9/scripts/iam_review.py          # after source day9/scripts/env.sh <your-id>
    python3 day9/scripts/iam_review.py -v       # plus every statement of every policy

For each role: who may assume it, which managed policies are attached, and every statement whose Resource is "*"
or whose Action is a wildcard. A few actions have no resource-level permissions at all (AWS says so per action),
so "*" is the only possible resource: those are listed as OK, not as findings. The rest are findings for YOU to
judge in day9/reviews/m9-iam-review.md: keep (and say why), or fix.
"""
import json
import os
import sys
from urllib.parse import unquote

import boto3

# actions that do not support resource-level permissions: "*" is required, not lazy
NO_RESOURCE_LEVEL = {"ecr:getauthorizationtoken", "xray:puttracesegments", "xray:puttelemetryrecords",
                     "cloudwatch:putmetricdata", "logs:describeloggroups", "ec2:describenetworkinterfaces",
                     "ec2:createnetworkinterface", "ec2:deletenetworkinterface", "ec2:assignprivateipaddresses",
                     "ec2:unassignprivateipaddresses", "s3:listallmybuckets"}


def as_list(x):
    return x if isinstance(x, list) else [x]


def judge(stmt):
    """-> list of (level, text) for one Allow statement."""
    if stmt.get("Effect") != "Allow":
        return []
    actions = [a.lower() for a in as_list(stmt.get("Action", []))]
    resources = as_list(stmt.get("Resource", []))
    out = []
    wild_actions = [a for a in actions if a == "*" or a.endswith(":*")]
    if wild_actions:
        out.append(("FINDING", f"wildcard action {', '.join(wild_actions)}"))
    if "*" in resources:
        need = [a for a in actions if a not in NO_RESOURCE_LEVEL]
        if need:
            out.append(("FINDING", f"Resource \"*\" for {', '.join(need[:6])}{' ...' if len(need) > 6 else ''}"))
        else:
            out.append(("OK", f"Resource \"*\" for {', '.join(actions)} (no resource-level permissions exist)"))
    return out


def stack_roles(cfn, stack):
    try:
        res = cfn.get_paginator("list_stack_resources").paginate(StackName=stack)
        return [(r["LogicalResourceId"], r["PhysicalResourceId"]) for p in res for r in p["StackResourceSummaries"]
                if r["ResourceType"] == "AWS::IAM::Role"]
    except cfn.exceptions.ClientError:
        return None


def main():
    learner = os.environ.get("L")
    if not learner:
        print("L is not set: source day9/scripts/env.sh <your-id>", file=sys.stderr); return 2
    verbose = "-v" in sys.argv
    cfn, iam = boto3.client("cloudformation"), boto3.client("iam")
    findings = 0
    for stack in (f"accelya-m4-{learner}", f"accelya-m5-{learner}", f"accelya-m8-{learner}"):
        roles = stack_roles(cfn, stack)
        if roles is None:
            print(f"{stack}: not deployed"); continue
        print(f"{stack}: {len(roles)} role(s)")
        for logical, name in roles:
            role = iam.get_role(RoleName=name)["Role"]
            trust = sorted({p for s in role["AssumeRolePolicyDocument"]["Statement"]
                            for p in as_list(s.get("Principal", {}).get("Service", []))})
            boundary = "boundary" if role.get("PermissionsBoundary") else "no boundary"
            print(f"  {logical}  ({name})  assumed by {', '.join(trust) or '?'}  [{boundary}]")
            docs = []
            for p in iam.list_attached_role_policies(RoleName=name)["AttachedPolicies"]:
                pol = iam.get_policy(PolicyArn=p["PolicyArn"])["Policy"]
                doc = iam.get_policy_version(PolicyArn=p["PolicyArn"], VersionId=pol["DefaultVersionId"])["PolicyVersion"]["Document"]
                owner = "AWS-managed" if p["PolicyArn"].startswith("arn:aws:iam::aws:") else "customer-managed"
                print(f"    managed  {p['PolicyName']}  ({owner}: you don't control what it grants, or when it changes)")
                docs.append((p["PolicyName"], doc if isinstance(doc, dict) else json.loads(unquote(doc))))
            for pn in iam.list_role_policies(RoleName=name)["PolicyNames"]:
                doc = iam.get_role_policy(RoleName=name, PolicyName=pn)["PolicyDocument"]
                docs.append((pn, doc if isinstance(doc, dict) else json.loads(unquote(doc))))
            for pn, doc in docs:
                for stmt in as_list(doc.get("Statement", [])):
                    verdicts = judge(stmt)
                    for level, text in verdicts:
                        findings += level == "FINDING"
                        print(f"    {level:<7}  {pn}: {text}")
                    if verbose and not verdicts:
                        acts = ", ".join(as_list(stmt.get("Action", [])))[:90]
                        print(f"    scoped   {pn}: {acts}")
    print(f"{findings} finding(s) to judge. Record each in day9/reviews/m9-iam-review.md: keep (why) or fix (how).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
