"""Owner-run AWS tools, tested under moto only (no real AWS): the profile guard, outputs_to_env, smoke_aws (its
redaction thoroughly), publish_static, voice_aws, web_deploy.sh's guard."""
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from aws_helpers import (ACCOUNT, PUBLIC_BUCKET, RAW_BUCKET, REGION, TABLE,  # noqa: E402
                         create_resources, fake_aws_env, restore_environ)

import aws_guard  # noqa: E402
import outputs_to_env  # noqa: E402
import smoke_aws  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _restore_environ():
    yield from restore_environ()


@pytest.fixture
def moto_profile(tmp_path, monkeypatch):
    from moto import mock_aws

    fake_aws_env(monkeypatch, tmp_path, profile=True)
    monkeypatch.setattr(aws_guard, "ENV_AWS", tmp_path / "no-env-aws")
    for k in ("SBA_BUCKET_RAW", "SBA_BUCKET_PUBLIC", "SBA_TABLE", "SBA_PIPELINE_ARN", "SBA_API_BASE_URL",
              "SBA_PUBLIC_BASE", "SBA_CLOUDFRONT_DOMAIN"):
        monkeypatch.delenv(k, raising=False)
    with mock_aws():
        yield tmp_path


# ---------------- the guard ----------------
@pytest.mark.parametrize("profile,region", [(None, None), ("default", "ap-south-1"), ("winterhacks", None),
                                            ("winterhacks", "us-east-1"), ("WinterHacks", "ap-south-1")])
def test_guard_refuses(monkeypatch, capsys, profile, region):
    for k, v in (("AWS_PROFILE", profile), ("AWS_REGION", region)):
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    for mod in (outputs_to_env, smoke_aws):
        with pytest.raises(SystemExit) as e:
            mod.main(["--dry-run"])
        assert e.value.code == 2
    assert "refusing" in capsys.readouterr().err


def test_guard_accepts_exactly(monkeypatch):
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    aws_guard.require_profile("x")


def test_load_env_aws_overrides(tmp_path, monkeypatch):
    f = tmp_path / ".env.aws"
    f.write_text("# c\nSBA_TABLE=sba\nSBA_BUCKET_RAW=raw-b  # note\n\nbad line\n")
    monkeypatch.setenv("SBA_TABLE", "local-value")
    assert aws_guard.load_env_aws(f) == {"SBA_TABLE": "sba", "SBA_BUCKET_RAW": "raw-b"}
    assert os.environ["SBA_TABLE"] == "sba"


# ---------------- outputs_to_env (CloudFormation via botocore's Stubber: moto's needs extra packages) -------
def _cfn_session(monkeypatch, stacks: dict):
    """A session whose CloudFormation client answers describe_stacks from `stacks` (name -> outputs | None)."""
    import datetime as dt

    import boto3
    from botocore.stub import Stubber

    cfn = boto3.client("cloudformation", region_name=REGION)
    stub = Stubber(cfn)
    for name in outputs_to_env.STACKS:
        outs = stacks.get(name)
        if outs is None:
            stub.add_client_error("describe_stacks", service_error_code="ValidationError",
                                  service_message=f"Stack with id {name} does not exist (account {ACCOUNT})",
                                  expected_params={"StackName": name})
            continue
        stub.add_response("describe_stacks", {"Stacks": [{
            "StackName": name, "StackId": f"arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{name}/x",
            "CreationTime": dt.datetime(2026, 12, 19), "StackStatus": "CREATE_COMPLETE",
            "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in outs.items()]}]},
            {"StackName": name})
    stub.activate()

    class S:
        def client(self, name):
            assert name == "cloudformation"
            return cfn

    monkeypatch.setattr(aws_guard, "boto3_session", lambda: S())
    return stub


def test_outputs_to_env(moto_profile, monkeypatch, capsys):
    arn = f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:sba-pipeline"
    stub = _cfn_session(monkeypatch, {
        "SbaStateful": {"RawBucketName": "sbastateful-raw-1", "PublicBucketName": "sbastateful-public-1",
                        "TableName": "sba"},
        "SbaCompute": {"PipelineArn": arn, "ApiUrl": "https://abc.execute-api.ap-south-1.amazonaws.com"},
        "SbaWeb": {"CloudFrontDomain": "d111.cloudfront.net"}})
    assert outputs_to_env.main([]) == 0
    stub.assert_no_pending_responses()
    out = capsys.readouterr()
    lines = dict(line.split("=", 1) for line in out.out.splitlines() if line and not line.startswith("#"))
    assert lines == {"AWS_PROFILE": "winterhacks", "AWS_REGION": "ap-south-1", "SBA_BUCKET_RAW": "sbastateful-raw-1",
                     "SBA_BUCKET_PUBLIC": "sbastateful-public-1", "SBA_TABLE": "sba", "SBA_PIPELINE_ARN": arn,
                     "SBA_API_URL": "https://abc.execute-api.ap-south-1.amazonaws.com",
                     "SBA_CLOUDFRONT_DOMAIN": "d111.cloudfront.net", "SBA_PUBLIC_BASE": "https://d111.cloudfront.net",
                     "SBA_API_BASE_URL": "https://d111.cloudfront.net/v1",
                     "SBA_PASSCODE_PARAM": "/sba/write-passcode"}
    # the account id appears only inside the ARN line
    assert [line for line in out.out.splitlines() if ACCOUNT in line] == [f"SBA_PIPELINE_ARN={arn}"]
    assert ACCOUNT not in out.err
    # round trip: the lines load back through aws_guard
    f = moto_profile / ".env.aws"
    f.write_text(out.out)
    assert aws_guard.load_env_aws(f)["SBA_TABLE"] == "sba"


def test_outputs_to_env_missing_stack(moto_profile, monkeypatch, capsys):
    _cfn_session(monkeypatch, {"SbaStateful": {"TableName": "sba"}})
    assert outputs_to_env.main([]) == 1
    err = capsys.readouterr().err
    assert "stack SbaCompute: ValidationError" in err and "output PipelineArn not found" in err
    assert ACCOUNT not in err


def test_outputs_to_env_dry_run_makes_no_call(monkeypatch, capsys):
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setattr(aws_guard, "boto3_session", lambda: pytest.fail("dry run made a call"))
    assert outputs_to_env.main(["--dry-run"]) == 0
    assert "would:" in capsys.readouterr().err


# ---------------- smoke_aws: redaction ----------------
def test_redact_account_and_numbers():
    doc = {"arn": f"arn:aws:iam::{ACCOUNT}:user/owner", "Account": ACCOUNT, "acct_int": int(ACCOUNT),
           "other": "role 210987654321 in text", "ms": 1797530000123, "small": 42, "phone_like": "9876543210",
           f"key-{ACCOUNT}": "v", "nested": [{"x": [f"{ACCOUNT}"]}], "ok": True, "none": None, "f": 1.5}
    r = smoke_aws.redact(doc, ACCOUNT)
    assert r["arn"] == "arn:aws:iam::<acct>:user/owner" and r["Account"] == "<acct>" and r["acct_int"] == "<acct>"
    assert r["other"] == "role <acct> in text"  # any 12-digit run, not only this account
    assert r["ms"] == 1797530000123 and r["small"] == 42 and r["phone_like"] == "9876543210"
    assert "key-<acct>" in r and r["nested"] == [{"x": ["<acct>"]}]
    assert r["ok"] is True and r["none"] is None and r["f"] == 1.5
    assert ACCOUNT not in json.dumps(r)


# Fake access-key-shaped ids, assembled at run time so the repo's secret scan has nothing key-shaped to flag.
FAKE_AKIA = "AK" + "IA" + "TESTTESTTESTTEST"
FAKE_ASIA = "AS" + "IA" + "TESTTESTTESTTEST"
FAKE_AIDA = "AI" + "DA" + "TESTTESTTESTTESTT"
FAKE_AROA = "AR" + "OA" + "TESTTESTTESTTESTT"


def test_redact_drops_presigned_urls():
    url = (f"https://{RAW_BUCKET}.s3.{REGION}.amazonaws.com/raw/D/chunk-00000.json.gz?X-Amz-Algorithm=AWS4-HMAC-SHA256"
           f"&X-Amz-Credential={FAKE_AKIA}%2F20261219%2F{REGION}%2Fs3%2Faws4_request&X-Amz-Signature=abc")
    legacy = f"https://b.s3.amazonaws.com/k?AWSAccessKeyId={FAKE_AKIA}&Signature=x&Expires=1"
    cf = "https://d1.cloudfront.net/x?Expires=1&Signature=abc&Key-Pair-Id=K"
    doc = {"url": url, "keep": "https://d111.cloudfront.net/packs/blr/latest.json",
           "list": [url, "a", legacy, cf, {"u": url, "v": 1}], "only": {"u": url}}
    r = smoke_aws.redact(doc)
    assert "url" not in r and r["keep"] == doc["keep"]
    assert r["list"] == ["a", {"v": 1}] and r["only"] == {}
    s = json.dumps(r)
    assert "Signature" not in s and FAKE_AKIA not in s
    assert smoke_aws.redact(url) is None


def test_redact_emails_keys_and_types():
    import datetime as dt
    from decimal import Decimal

    doc = {"Subscribers": [{"Address": "owner.name+aws@example.co.in", "SubscriptionType": "EMAIL"}],
           "msg": "alert to a@b.io and c.d@e-f.com", "UserId": FAKE_AIDA,
           "role": f"{FAKE_AROA}:botocore-session-1", "key": FAKE_ASIA,
           "when": dt.datetime(2026, 12, 19, 4, 0, tzinfo=dt.timezone.utc), "d": Decimal("2.50"), "n": Decimal("7"),
           "blob": b"\x00\x01", "tuple": (1, "x@y.org"), "obj": Path("/tmp/x")}
    r = smoke_aws.redact(doc)
    assert r["Subscribers"] == [{"Address": "<email>", "SubscriptionType": "EMAIL"}]
    assert r["msg"] == "alert to <email> and <email>"
    assert r["UserId"] == "<key-id>" and r["role"] == "<key-id>:botocore-session-1" and r["key"] == "<key-id>"
    assert r["when"] == "2026-12-19T04:00:00+00:00" and r["d"] == 2.5 and r["n"] == 7
    assert r["blob"] == "<2 bytes>" and r["tuple"] == [1, "<email>"] and r["obj"] == "/tmp/x"
    json.dumps(r)  # JSON-safe


# ---------------- smoke_aws: the checks, under moto ----------------
class _Session:
    """The moto boto3 session, with a fake Lambda client (moto would need Docker to invoke)."""

    def __init__(self, fail_lambda=False):
        import boto3

        self.s = boto3.Session(region_name=REGION)
        self.fail_lambda = fail_lambda

    def client(self, name):
        if name != "lambda":
            return self.s.client(name)
        fail = self.fail_lambda

        class L:
            def get_account_settings(self):
                return {"AccountLimit": {"ConcurrentExecutions": 10, "UnreservedConcurrentExecutions": 10}}

            def invoke(self, FunctionName, Payload):
                if fail:
                    return {"StatusCode": 200, "FunctionError": "Unhandled",
                            "Payload": io.BytesIO(b'{"errorMessage": "No module named scipy"}')}
                return {"StatusCode": 200, "Payload": io.BytesIO(b'{"numpy": "x", "scipy": "y"}')}

        return L()


def test_smoke_writes_redacted_evidence(moto_profile, capsys):
    import boto3

    res = create_resources()
    boto3.client("ssm", region_name=REGION).put_parameter(Name="/sba/write-passcode", Value="secret-pass",
                                                          Type="SecureString")
    boto3.client("budgets", region_name=REGION).create_budget(
        AccountId=ACCOUNT, Budget={"BudgetName": "sba", "BudgetLimit": {"Amount": "40", "Unit": "USD"},
                                   "TimeUnit": "MONTHLY", "BudgetType": "COST",
                                   "CostTypes": {"IncludeCredit": False}},
        NotificationsWithSubscribers=[{"Notification": {"NotificationType": "ACTUAL", "ComparisonOperator":
                                                        "GREATER_THAN", "Threshold": 5.0},
                                       "Subscribers": [{"SubscriptionType": "EMAIL", "Address": "o@example.com"}]}])
    env = moto_profile / ".env.aws"
    env.write_text(f"SBA_BUCKET_RAW={res['raw']}\nSBA_BUCKET_PUBLIC={res['public']}\nSBA_TABLE={res['table']}\n"
                   "SBA_API_BASE_URL=https://d111.cloudfront.net/v1\n")
    aws_guard.ENV_AWS = env
    health = {"ok": True, "adapters": {"storage": "s3", "store": "dynamodb", "workflow": "stepfunctions"},
              "debug": f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:api"}
    out_dir = moto_profile / "evidence"
    rc = smoke_aws.main(["--function", "SbaCompute-ScipySmoke", "--out-dir", str(out_dir)], session=_Session(),
                        http_get=lambda url: json.dumps(health).encode())
    files = list(out_dir.glob("smoke-aws-*.json"))
    assert len(files) == 1
    text = files[0].read_text()
    doc = json.loads(text)
    by = {c["name"]: c for c in doc["checks"]}
    assert ACCOUNT not in text and "secret-pass" not in text and "o@example.com" not in text
    assert by["caller_identity"]["detail"]["account"] == "<acct>"
    assert by["lambda_scipy_smoke"]["ok"] and by["lambda_scipy_smoke"]["detail"]["payload"]["scipy"] == "y"
    assert by["lambda_account_settings"]["detail"]["ConcurrentExecutions"] == 10
    assert by["table"]["ok"] and by["table"]["detail"]["keys"] == ["pk", "sk"]
    assert by["passcode_parameter (metadata only)"]["detail"] == {"name": "/sba/write-passcode", "found": True,
                                                                  "type": "SecureString"}
    assert by["api_health"]["ok"] and by["api_health"]["detail"]["debug"].endswith(":<acct>:function:api")
    assert by["budgets_exclude_credits"]["ok"]
    assert not by["stacks"]["ok"]  # no stacks deployed in this moto account
    assert rc == 1  # any failed check -> exit 1
    assert "FAIL stacks" in capsys.readouterr().out


def test_smoke_failed_invoke_recorded(moto_profile):
    out_dir = moto_profile / "ev"
    smoke_aws.main(["--function", "f", "--out-dir", str(out_dir)], session=_Session(fail_lambda=True))
    doc = json.loads(next(out_dir.glob("*.json")).read_text())
    c = next(c for c in doc["checks"] if c["name"] == "lambda_scipy_smoke")
    assert c["ok"] is False and c["detail"]["function_error"] == "Unhandled"


def test_smoke_dry_run(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setattr(aws_guard, "ENV_AWS", tmp_path / "none")
    monkeypatch.setattr(aws_guard, "boto3_session", lambda: pytest.fail("dry run made a call"))
    assert smoke_aws.main(["--dry-run", "--function", "f", "--out-dir", str(tmp_path / "ev")]) == 0
    assert "lambda invoke f" in capsys.readouterr().out and not (tmp_path / "ev").exists()


# ---------------- web_deploy.sh ----------------
def _run_sh(env_extra, *args, tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    (fake_bin / "aws").write_text("#!/bin/sh\necho CALLED-AWS \"$@\" >> \"$AWS_LOG\"\nexit 0\n")
    (fake_bin / "aws").chmod(0o755)
    env = {"PATH": f"{fake_bin}:{os.environ['PATH']}", "AWS_LOG": str(tmp_path / "aws.log"), "HOME": str(tmp_path),
           **env_extra}
    return subprocess.run(["bash", str(REPO / "tools" / "web_deploy.sh"), *args], env=env, capture_output=True,
                          text=True, cwd=tmp_path)


def test_web_deploy_refuses_without_profile(tmp_path):
    r = _run_sh({"AWS_REGION": "ap-south-1"}, "--dry-run", tmp_path=tmp_path)
    assert r.returncode == 2 and "refusing" in r.stderr
    r = _run_sh({"AWS_PROFILE": "winterhacks", "AWS_REGION": "us-east-1"}, tmp_path=tmp_path)
    assert r.returncode == 2
    assert not (tmp_path / "aws.log").exists()


def test_web_deploy_dry_run_prints_scoped_commands(tmp_path):
    env_aws = tmp_path / ".env.aws"
    env_aws.write_text("SBA_BUCKET_PUBLIC=sbastateful-public-1\nSBA_CLOUDFRONT_DOMAIN=d111.cloudfront.net\n")
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>")
    r = _run_sh({"AWS_PROFILE": "winterhacks", "AWS_REGION": "ap-south-1", "SBA_ENV_AWS": str(env_aws),
                 "SBA_WEB_DIST": str(dist)}, "--dry-run", tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "s3 sync" in r.stdout and "s3://sbastateful-public-1/app/ --delete" in r.stdout
    assert "create-invalidation" in r.stdout and "/index.html /sw.js" in r.stdout
    assert not (tmp_path / "aws.log").exists()  # a dry run calls nothing
