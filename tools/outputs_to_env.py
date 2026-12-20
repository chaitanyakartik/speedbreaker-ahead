"""Print `.env.aws` lines from the CloudFormation outputs of SbaStateful, SbaCompute and SbaWeb (AWS-MIGRATION §6).
THE OWNER RUNS THIS after a deploy:

    AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 uv run python tools/outputs_to_env.py > .env.aws

Read-only (cloudformation:DescribeStacks). Writes nothing itself; `.env.aws` is gitignored and never committed. The
12-digit account id appears only inside the ARN that `.env.aws` needs (SBA_PIPELINE_ARN); messages on stderr never
carry it.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aws_guard  # noqa: E402

STACKS = ("SbaStateful", "SbaCompute", "SbaWeb")
# stack output -> .env.aws variable
OUTPUTS = {
    "RawBucketName": "SBA_BUCKET_RAW",
    "PublicBucketName": "SBA_BUCKET_PUBLIC",
    "TableName": "SBA_TABLE",
    "PipelineArn": "SBA_PIPELINE_ARN",
    "ApiUrl": "SBA_API_URL",
    "CloudFrontDomain": "SBA_CLOUDFRONT_DOMAIN",
}
ACCOUNT_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")


def collect(cfn) -> tuple[dict, list[str]]:
    """{OutputKey: value} over the three stacks, and problems (missing stacks/outputs) without account ids."""
    from botocore.exceptions import ClientError

    found, problems = {}, []
    for stack in STACKS:
        try:
            r = cfn.describe_stacks(StackName=stack)["Stacks"][0]
        except ClientError as e:
            problems.append(f"stack {stack}: {e.response.get('Error', {}).get('Code', 'error')}")
            continue
        status = r.get("StackStatus", "")
        if not status.endswith("_COMPLETE") or "ROLLBACK" in status or "DELETE" in status:
            problems.append(f"stack {stack}: {status}")
        for o in r.get("Outputs") or []:
            if o.get("OutputKey") in OUTPUTS:
                found[o["OutputKey"]] = o["OutputValue"]
    for k in OUTPUTS:
        if k not in found:
            problems.append(f"output {k} not found")
    return found, problems


def env_lines(found: dict) -> list[str]:
    lines = ["# .env.aws: written by tools/outputs_to_env.py from the SbaStateful/SbaCompute/SbaWeb outputs.",
             "# Gitignored; never commit. Regenerate after every deploy.",
             f"AWS_PROFILE={aws_guard.PROFILE}", f"AWS_REGION={aws_guard.REGION}"]
    for out, var in OUTPUTS.items():
        if out in found:
            lines.append(f"{var}={found[out]}")
    if "CloudFrontDomain" in found:
        lines.append(f"SBA_PUBLIC_BASE=https://{found['CloudFrontDomain']}")
        lines.append(f"SBA_API_BASE_URL=https://{found['CloudFrontDomain']}/v1")
    lines += ["SBA_PASSCODE_PARAM=/sba/write-passcode",
              "# To point the laptop's API / make process / make rebuild at AWS, export these as well:",
              "# SBA_STORAGE=s3  SBA_STORE=dynamodb  SBA_WORKFLOW=deferred"]
    return lines


def redact_account(s: str) -> str:
    return ACCOUNT_RE.sub("<acct>", s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="CloudFormation outputs -> .env.aws lines on stdout")
    ap.add_argument("--dry-run", action="store_true", help="print what would be read; make no AWS call")
    a = ap.parse_args(argv)
    aws_guard.require_profile("outputs_to_env")
    if a.dry_run:
        print(f"would: cloudformation describe-stacks for {', '.join(STACKS)} in {aws_guard.REGION} "
              f"(profile {aws_guard.PROFILE}) and print {', '.join(OUTPUTS.values())}, SBA_PUBLIC_BASE",
              file=sys.stderr)
        return 0
    cfn = aws_guard.boto3_session().client("cloudformation")
    found, problems = collect(cfn)
    for p in problems:
        print("WARNING: " + redact_account(p), file=sys.stderr)
    if not found:
        print("no outputs found: deploy the stacks first (AWS-MIGRATION §6)", file=sys.stderr)
        return 1
    print("\n".join(env_lines(found)))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
