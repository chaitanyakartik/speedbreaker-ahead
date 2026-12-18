"""Deploy-time wiring that moto alone would hide (docs/LEARNINGS.md 2026-12-18 W5 lines):

1. Which AWS API operations the `api` Lambda's code path really calls, recorded with a botocore `before-call` hook
   while the phone's flow runs over S3 + DynamoDB + Step Functions in moto. infra/stacks/compute_stack.py's ApiRole
   must allow every one of them.
2. How the Step Functions chain passes state: a LambdaInvoke task with payload_response_only and the default
   ResultPath replaces the state with the step's output, so each step must receive what the next one reads.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aws_helpers import (PUBLIC_BUCKET, RAW_BUCKET, REGION, TABLE, create_resources,  # noqa: E402
                         create_state_machine, fake_aws_env)
from fake_drives import straight_drive  # noqa: E402
from pipeline_helpers import FAKE_OUTPUT, chunk_bytes, fake_detect_drive, fake_ports, ingest  # noqa: E402

from sba import config  # noqa: E402
from sba.pipeline import steps as S  # noqa: E402

# What the api code path calls (IAM action names). Compare with ApiRole in infra/stacks/compute_stack.py, which
# grants s3:PutObject (raw/*), s3:ListBucket, dynamodb:GetItem/Query/PutItem/UpdateItem, states:StartExecution,
# ssm:GetParameter: the starred ones below are NOT granted there yet (reported to the integrator).
API_ACTIONS = {
    "s3:PutObject",               # drive.json (PUT drive), and the presigned chunk PUT is signed as PutObject
    "s3:ListBucket",              # missing-chunks check (ListObjectsV2)
    "s3:GetObject",               # * complete: HeadObject + GetObject of raw/<id>/drive.json
    "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query",
    "dynamodb:Scan",              # * routes._running_runs: scan_prefix("RUN#")
    "states:StartExecution",
    "states:DescribeExecution",   # * is_running / GET /v1/runs
    "states:GetExecutionHistory",  # * GET /v1/runs step list
    "ssm:GetParameter",
}
# botocore operation -> IAM action
OP_TO_ACTION = {("s3", "HeadObject"): "s3:GetObject", ("s3", "ListObjectsV2"): "s3:ListBucket"}


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    import boto3
    from moto import mock_aws

    from sba.api import auth, routes

    fake_aws_env(monkeypatch, tmp_path)
    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)
    with mock_aws():
        create_resources()
        arn = create_state_machine()
        boto3.client("ssm", region_name=REGION).put_parameter(Name="/sba/write-passcode", Value="pw",
                                                              Type="SecureString")
        boto3.client("ssm", region_name=REGION).put_parameter(
            Name="/sba/login", Value=json.dumps({"username": "u1", "password": "p1"}), Type="SecureString")
        boto3.client("ssm", region_name=REGION).put_parameter(Name="/sba/auth-secret", Value="s1",
                                                              Type="SecureString")
        for k, v in {"SBA_STORAGE": "s3", "SBA_STORE": "dynamodb", "SBA_WORKFLOW": "stepfunctions",
                     "SBA_BUCKET_RAW": RAW_BUCKET, "SBA_BUCKET_PUBLIC": PUBLIC_BUCKET, "SBA_TABLE": TABLE,
                     "SBA_PIPELINE_ARN": arn, "SBA_PASSCODE_PARAM": "/sba/write-passcode",
                     "SBA_LOGIN_PARAM": "/sba/login", "SBA_AUTH_SECRET_PARAM": "/sba/auth-secret",
                     "AWS_LAMBDA_FUNCTION_NAME": "sba-api"}.items():
            monkeypatch.setenv(k, v)
        routes._ports_cache.clear()
        config.reset_passcode_cache()
        auth.reset_cache()
        seen: set[tuple[str, str]] = set()

        def hook(model, **kw):
            seen.add((model.service_model.endpoint_prefix, model.name))

        orig = boto3.session.Session.client

        def client(self, *a, **kw):
            c = orig(self, *a, **kw)
            c.meta.events.register("before-call", hook)
            return c

        monkeypatch.setattr(boto3.session.Session, "client", client)
        monkeypatch.setattr(boto3.session.Session, "resource", _resource_with(hook))
        try:
            yield seen
        finally:
            routes._ports_cache.clear()
            config.reset_passcode_cache()
            auth.reset_cache()


def _resource_with(hook):
    import boto3

    orig = boto3.session.Session.resource

    def resource(self, *a, **kw):
        r = orig(self, *a, **kw)
        r.meta.client.meta.events.register("before-call", hook)
        return r

    return resource


def _iam(seen) -> set[str]:
    out = set()
    for svc, op in seen:
        svc = {"states": "states", "dynamodb": "dynamodb", "s3": "s3", "ssm": "ssm"}.get(svc, svc)
        out.add(OP_TO_ACTION.get((svc, op), f"{svc}:{op}"))
    return out


def test_api_flow_actions(recorded):
    from sba.api import routes

    did = straight_drive(1_797_530_000_000, tag=7)[0]["drive_id"]
    pw = {"x-sba-passcode": "pw"}

    def call(m, p, body=None, query=None):
        st, _, out = routes.handle(m, p, query or {}, pw, json.dumps(body).encode() if body is not None else b"")
        return st, json.loads(out)

    assert call("GET", "/v1/health")[0] == 200
    assert call("PUT", f"/v1/drives/{did}", {"schema": "sba.drive/1", "drive_id": did})[0] == 201
    st, url = call("POST", f"/v1/drives/{did}/chunks/0/url", {"content_type": "application/gzip"})
    assert st == 200
    ports = routes.get_ports()
    ports.storage.put_bytes(f"raw/{did}/chunk-00000.json.gz", chunk_bytes(did), "application/gzip")  # the phone
    assert call("POST", f"/v1/drives/{did}/complete", {"n_chunks": 1})[0] == 202
    assert call("GET", f"/v1/runs/{did}-a1")[0] == 200
    assert call("GET", f"/v1/drives/{did}")[0] == 200
    assert call("GET", "/v1/hazards")[0] == 200
    assert call("GET", "/v1/eval/latest")[0] == 404
    # login (SSM /sba/login + /sba/auth-secret), the drives list/detail with the token, a pack through the API
    st, _, out = routes.handle("POST", "/v1/auth/login", {}, {},
                               json.dumps({"username": "u1", "password": "p1"}).encode())
    assert st == 200
    tok = {"authorization": "Bearer " + json.loads(out)["token"]}
    st, _, out = routes.handle("GET", "/v1/drives", {}, tok, b"")
    assert st == 200 and json.loads(out)["drives"][0]["drive_id"] == did
    st, _, out = routes.handle("GET", f"/v1/drives/{did}", {}, tok, b"")
    assert st == 200 and json.loads(out)["drive"]["drive_id"] == did  # moto runs no steps
    st, _, _ = routes.handle("GET", "/v1/drives", {}, {}, b"")
    assert st == 401
    ports.storage.put_bytes("pub/packs/blr/latest.json", b"{}", "application/json")
    assert routes.handle("GET", "/v1/packs/blr/latest.json", {}, {}, b"")[0] == 200
    assert routes.handle("GET", "/v1/packs/blr/nope.json", {}, {}, b"")[0] == 404
    used = _iam(recorded)
    # the presign itself makes no call; the phone's PUT is authorised as s3:PutObject on the api role
    assert used | {"s3:PutObject"} == API_ACTIONS, sorted(used ^ API_ACTIONS)


def test_state_passing_through_the_chain(tmp_path, monkeypatch):
    """Feeds each Lambda handler's return value to the next, as the CDK chain (default ResultPath "$") does."""
    from sba import lambdas
    from sba.pipeline.definition import STEPS

    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)
    ports = fake_ports(tmp_path)
    d = straight_drive(1_797_530_000_000, tag=8)
    ingest(ports, *d)
    monkeypatch.setattr(lambdas, "_PORTS", ports)
    did = d[0]["drive_id"]
    state = {"drive_id": did, "n_chunks": 1, "run_id": f"{did}-a1"}  # SfnWorkflow.start's execution input
    for step in STEPS:
        state = getattr(lambdas, step)(state)
    assert ports.store.get(f"DRIVE#{did}", "META")["status"] == "done"
    assert FAKE_OUTPUT  # the fake detector was used
