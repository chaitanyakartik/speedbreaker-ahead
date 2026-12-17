"""Test-only helpers for the AWS adapters: everything runs inside moto (`mock_aws`), never against a real endpoint.

`fake_aws_env` points boto3 at fake credentials (including a fake `winterhacks` profile in temp config files, so the
owner-run tools can be tested with AWS_PROFILE=winterhacks) and clears anything that could reach a real account.
"""
from __future__ import annotations

import json

REGION = "ap-south-1"
ACCOUNT = "123456789012"  # moto's default account id
RAW_BUCKET = "sba-raw-test"
PUBLIC_BUCKET = "sba-public-test"
TABLE = "sba"


def fake_aws_env(monkeypatch, tmp_path, profile: bool = False) -> None:
    for k in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_SESSION_TOKEN", "AWS_SECURITY_TOKEN", "AWS_ENDPOINT_URL",
              "AWS_LAMBDA_FUNCTION_NAME", "SBA_PASSCODE_PARAM"):
        monkeypatch.delenv(k, raising=False)
    cfg = tmp_path / "aws-config"
    cred = tmp_path / "aws-credentials"
    cfg.write_text(f"[default]\nregion = {REGION}\n[profile winterhacks]\nregion = {REGION}\n")
    cred.write_text("[default]\naws_access_key_id = testing\naws_secret_access_key = testing\n"
                    "[winterhacks]\naws_access_key_id = testing\naws_secret_access_key = testing\n")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(cred))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_REGION", REGION)
    if profile:
        monkeypatch.setenv("AWS_PROFILE", "winterhacks")


def create_resources(raw=RAW_BUCKET, public=PUBLIC_BUCKET, table=TABLE) -> dict:
    """The SbaStateful resources, in moto (call inside mock_aws)."""
    import boto3

    s3 = boto3.client("s3", region_name=REGION)
    for b in (raw, public):
        s3.create_bucket(Bucket=b, CreateBucketConfiguration={"LocationConstraint": REGION})
    ddb = boto3.client("dynamodb", region_name=REGION)
    ddb.create_table(TableName=table, BillingMode="PAY_PER_REQUEST",
                     AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                           {"AttributeName": "sk", "AttributeType": "S"}],
                     KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                                {"AttributeName": "sk", "KeyType": "RANGE"}])
    return {"raw": raw, "public": public, "table": table}


def create_state_machine(name: str = "sba-pipeline") -> str:
    """A stand-in pipeline state machine in moto (moto does not run Lambda tasks); returns its ARN."""
    import boto3

    sfn = boto3.client("stepfunctions", region_name=REGION)
    definition = {"StartAt": "Detect", "States": {"Detect": {"Type": "Pass", "End": True}}}
    return sfn.create_state_machine(name=name, definition=json.dumps(definition),
                                    roleArn=f"arn:aws:iam::{ACCOUNT}:role/sba-test")["stateMachineArn"]


def aws_ports(params=None, workflow="inproc", public_base=""):
    """S3 + DynamoDB ports over the moto resources (call inside mock_aws after create_resources)."""
    from sba.adapters.aws.dynamo_store import DynamoStore
    from sba.adapters.aws.s3_storage import S3Storage
    from sba.adapters.local.inproc_workflow import InprocWorkflow
    from sba.config import Ports, load_params

    ports = Ports(storage=S3Storage(RAW_BUCKET, PUBLIC_BUCKET, region=REGION, public_base=public_base),
                  store=DynamoStore(TABLE, region=REGION), workflow=None, params=params or load_params())
    ports.workflow = InprocWorkflow(ports, mode=workflow, sync=True)
    return ports


def restore_environ():
    """A generator for an autouse fixture: tools load .env.aws straight into os.environ; put it back afterwards."""
    import os

    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)
