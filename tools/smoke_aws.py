"""`make smoke-aws` (AWS-MIGRATION §6, §7 M0 + first deploy): the read-only account and stack checks, plus one
invocation of the `scipy_smoke` handler when a function name is given. THE OWNER RUNS THIS:

    AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 uv run python tools/smoke_aws.py [--function <ScipySmokeFnName>]

Checks (each read-only; a failure is recorded, not fatal): caller identity; the three stacks' status; Polly lists
Kajal neural for en-IN (and hi-IN, Tier 2); Lambda account settings (ConcurrentExecutions); budgets exclude credits;
with `.env.aws`: both buckets, the table, the state machine, the SSM passcode parameter's metadata (never its value),
and `GET <api>/health`. M0 steps that create things (the CloudFront distribution, the one-state machine, a Polly
synthesis) stay manual, as AWS-MIGRATION §7 says.

Writes REDACTED JSON only, to docs/evidence/smoke-aws-<UTC>.json: account id -> <acct> (and any 12-digit number),
presigned URLs dropped, email addresses removed, access-key-like ids -> <key-id>.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aws_guard  # noqa: E402

EVIDENCE = aws_guard.REPO_ROOT / "docs" / "evidence"
STACKS = ("SbaStateful", "SbaCompute", "SbaWeb")
ACCOUNT_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
KEY_ID_RE = re.compile(r"\b(?:AKIA|ASIA|AIDA|AROA|AIPA|ANPA|ANVA|APKA)[A-Z0-9]{12,}\b")
PRESIGNED_MARKERS = ("X-Amz-Signature=", "X-Amz-Credential=", "x-amz-signature=", "x-amz-credential=",
                     "X-Amz-Security-Token=", "AWSAccessKeyId=")
DROPPED = object()


# ---------------- redaction (pure; tested) ----------------
def is_presigned(s: str) -> bool:
    return any(m in s for m in PRESIGNED_MARKERS) or ("Signature=" in s and "Expires=" in s)


def redact_str(s: str, account: str | None = None) -> str:
    if account:
        s = s.replace(account, "<acct>")
    s = ACCOUNT_RE.sub("<acct>", s)
    s = EMAIL_RE.sub("<email>", s)
    return KEY_ID_RE.sub("<key-id>", s)


def redact(obj, account: str | None = None):
    """A JSON-safe, redacted copy: account ids -> <acct>, presigned URLs dropped (the dict entry or list element
    disappears), emails -> <email>, access-key ids -> <key-id>; datetimes -> ISO strings; bytes summarised."""
    def walk(o):
        if isinstance(o, str):
            return DROPPED if is_presigned(o) else redact_str(o, account)
        if isinstance(o, bool) or o is None:
            return o
        if isinstance(o, int):
            return "<acct>" if len(str(abs(o))) == 12 else o
        if isinstance(o, float):
            return o
        if isinstance(o, Decimal):
            return walk(int(o) if o == o.to_integral_value() else float(o))
        if isinstance(o, (dt.datetime, dt.date)):
            return o.isoformat()
        if isinstance(o, (bytes, bytearray)):
            return f"<{len(o)} bytes>"
        if isinstance(o, dict):
            out = {}
            for k, v in o.items():
                w = walk(v)
                if w is not DROPPED:
                    out[redact_str(str(k), account)] = w
            return out
        if isinstance(o, (list, tuple, set)):
            return [w for w in (walk(v) for v in o) if w is not DROPPED]
        return walk(str(o))

    r = walk(obj)
    return None if r is DROPPED else r


# ---------------- checks ----------------
def _err(e) -> str:
    resp = getattr(e, "response", None)
    if isinstance(resp, dict):
        return f"{resp.get('Error', {}).get('Code', type(e).__name__)}: {resp.get('Error', {}).get('Message', '')}"
    return f"{type(e).__name__}: {e}"


def run_checks(session, env: dict, function: str | None = None, http_get=None) -> tuple[list[dict], str | None]:
    """Every check as {"name","ok","detail"|"error"}; and the account id (for redaction, never written)."""
    checks: list[dict] = []
    account = None

    def check(name, fn):
        try:
            ok, detail = fn()
            checks.append({"name": name, "ok": bool(ok), "detail": detail})
        except Exception as e:  # each check is independent; a failure is evidence too
            checks.append({"name": name, "ok": False, "error": _err(e)})

    def ident():
        nonlocal account
        r = session.client("sts").get_caller_identity()
        account = r["Account"]
        return True, {"account": r["Account"], "arn": r["Arn"]}
    check("caller_identity", ident)

    def stacks():
        cfn = session.client("cloudformation")
        out = {}
        for s in STACKS:
            try:
                out[s] = cfn.describe_stacks(StackName=s)["Stacks"][0]["StackStatus"]
            except Exception as e:  # noqa: BLE001
                out[s] = _err(e)
        return all(v in ("CREATE_COMPLETE", "UPDATE_COMPLETE") for v in out.values()), out
    check("stacks", stacks)

    def polly(lang):
        def f():
            vs = session.client("polly").describe_voices(LanguageCode=lang, Engine="neural")["Voices"]
            names = sorted(v["Id"] for v in vs)
            return "Kajal" in names, {"language": lang, "engine": "neural", "voices": names}
        return f
    check("polly_en_IN_neural", polly("en-IN"))
    check("polly_hi_IN_neural (Tier 2)", polly("hi-IN"))

    def lambda_settings():
        r = session.client("lambda").get_account_settings()
        lim = r.get("AccountLimit", {})
        return True, {"ConcurrentExecutions": lim.get("ConcurrentExecutions"),
                      "UnreservedConcurrentExecutions": lim.get("UnreservedConcurrentExecutions")}
    check("lambda_account_settings", lambda_settings)

    def budget():
        if not account:
            return False, "no account id (caller_identity failed)"
        bs = session.client("budgets").describe_budgets(AccountId=account).get("Budgets") or []
        rows = [{"name": b["BudgetName"], "limit": b.get("BudgetLimit"),
                 "include_credit": (b.get("CostTypes") or {}).get("IncludeCredit")} for b in bs]
        return bool(rows) and all(r["include_credit"] is False for r in rows), rows
    check("budgets_exclude_credits", budget)

    if env.get("SBA_BUCKET_RAW") and env.get("SBA_BUCKET_PUBLIC"):
        def buckets():
            s3 = session.client("s3")
            out = {}
            for k in ("SBA_BUCKET_RAW", "SBA_BUCKET_PUBLIC"):
                s3.head_bucket(Bucket=env[k])
                pab = s3.get_public_access_block(Bucket=env[k])["PublicAccessBlockConfiguration"]
                out[k] = {"exists": True, "block_public_access": all(pab.values())}
            return all(v["block_public_access"] for v in out.values()), out
        check("buckets", buckets)
    if env.get("SBA_TABLE"):
        def table():
            t = session.client("dynamodb").describe_table(TableName=env["SBA_TABLE"])["Table"]
            mode = (t.get("BillingModeSummary") or {}).get("BillingMode")
            return t["TableStatus"] == "ACTIVE", {"status": t["TableStatus"], "billing": mode,
                                                  "keys": [k["AttributeName"] for k in t["KeySchema"]]}
        check("table", table)
    if env.get("SBA_PIPELINE_ARN"):
        def sm():
            r = session.client("stepfunctions").describe_state_machine(stateMachineArn=env["SBA_PIPELINE_ARN"])
            states = sorted(json.loads(r["definition"]).get("States", {}))
            return r.get("status") == "ACTIVE", {"type": r.get("type"), "status": r.get("status"), "states": states}
        check("pipeline_state_machine", sm)
    param = env.get("SBA_PASSCODE_PARAM") or "/sba/write-passcode"

    def passcode_param():
        ps = session.client("ssm").describe_parameters(
            ParameterFilters=[{"Key": "Name", "Values": [param]}]).get("Parameters") or []
        return bool(ps) and ps[0].get("Type") == "SecureString", {"name": param, "found": bool(ps),
                                                                   "type": ps[0].get("Type") if ps else None}
    check("passcode_parameter (metadata only)", passcode_param)
    if env.get("SBA_API_BASE_URL"):
        def health():
            body = (http_get or _http_get)(env["SBA_API_BASE_URL"].rstrip("/") + "/health")
            h = json.loads(body)
            return h.get("ok") is True and h.get("adapters", {}).get("storage") == "s3", h
        check("api_health", health)
    if function:
        def invoke():
            r = session.client("lambda").invoke(FunctionName=function, Payload=b"{}")
            payload = json.loads(r["Payload"].read() or b"null")
            return "FunctionError" not in r and isinstance(payload, dict) and "scipy" in payload, \
                {"function": function, "status": r.get("StatusCode"), "function_error": r.get("FunctionError"),
                 "payload": payload}
        check("lambda_scipy_smoke", invoke)
    return checks, account


def _http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=20) as r:  # noqa: S310 - https URL from .env.aws
        return r.read()


def main(argv=None, session=None, http_get=None, now=None) -> int:
    ap = argparse.ArgumentParser(description="read-only AWS smoke checks -> redacted JSON in docs/evidence/")
    ap.add_argument("--function", help="name of the deployed Lambda whose handler is sba.lambdas.scipy_smoke")
    ap.add_argument("--out-dir", default=str(EVIDENCE))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    aws_guard.require_profile("smoke_aws")
    aws_guard.load_env_aws()
    env = {k: os.environ.get(k, "") for k in ("SBA_BUCKET_RAW", "SBA_BUCKET_PUBLIC", "SBA_TABLE",
                                              "SBA_PIPELINE_ARN", "SBA_PASSCODE_PARAM", "SBA_API_BASE_URL")}
    if a.dry_run:
        print("would (read-only): sts get-caller-identity; cloudformation describe-stacks "
              f"{' '.join(STACKS)}; polly describe-voices en-IN/hi-IN neural; lambda get-account-settings; "
              "budgets describe-budgets" + ("; s3 head-bucket + get-public-access-block x2" if env["SBA_BUCKET_RAW"]
                                             else "")
              + ("; dynamodb describe-table" if env["SBA_TABLE"] else "")
              + ("; stepfunctions describe-state-machine" if env["SBA_PIPELINE_ARN"] else "")
              + "; ssm describe-parameters (metadata only)"
              + ("; GET <api>/health" if env["SBA_API_BASE_URL"] else "")
              + (f"; lambda invoke {a.function}" if a.function else ""))
        print(f"would write redacted JSON to {a.out_dir}/smoke-aws-<UTC>.json")
        return 0
    session = session or aws_guard.boto3_session()
    checks, account = run_checks(session, env, a.function, http_get)
    now = now or dt.datetime.now(dt.timezone.utc)
    doc = redact({"tool": "tools/smoke_aws.py", "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "region": aws_guard.REGION, "checks": checks}, account)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"smoke-aws-{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    f.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    for c in doc["checks"]:
        print(f"{'OK  ' if c['ok'] else 'FAIL'} {c['name']}" + (f"  ({c['error']})" if "error" in c else ""))
    print(f"wrote {f}")
    return 0 if all(c["ok"] for c in doc["checks"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
