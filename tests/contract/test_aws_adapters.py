"""AWS adapters under moto (no real AWS): the SPEC / STACK-LOCAL §10 contract test (float -> Decimal -> float),
pagination, the S3 public base, the per-port factory and the Lambda combination guard, the SSM passcode, and the
API Gateway payload-v2 shim over the AWS ports."""
import base64
import json
import math
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aws_helpers import (PUBLIC_BUCKET, RAW_BUCKET, REGION, TABLE, create_resources,  # noqa: E402
                         create_state_machine, fake_aws_env)

from sba import config  # noqa: E402
from sba.adapters.aws.dynamo_store import DynamoStore, from_dynamo, to_dynamo  # noqa: E402


@pytest.fixture
def aws(tmp_path, monkeypatch):
    from moto import mock_aws

    fake_aws_env(monkeypatch, tmp_path)
    with mock_aws():
        yield create_resources()


# ---------------- the contract test: float -> Decimal -> float ----------------
json_values = st.recursive(
    st.none() | st.booleans() | st.integers(min_value=-(2 ** 53), max_value=2 ** 53)
    | st.floats(allow_nan=False, allow_infinity=False, min_value=-1e12, max_value=1e12) | st.text(max_size=8),
    lambda kids: st.lists(kids, max_size=4) | st.dictionaries(st.text(min_size=1, max_size=6), kids, max_size=4),
    max_leaves=20)


def _same(a, b) -> bool:
    """Equal as JSON numbers: a float with an integral value may come back as an int (DynamoDB keeps no type)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b and (type(a) is type(b) or float(a).is_integer())
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b and type(a) is type(b)


@settings(max_examples=200, deadline=None)
@given(json_values)
def test_conversion_round_trip_property(v):
    assert _same(v, from_dynamo(to_dynamo(v)))


def test_conversion_is_exact_and_nested():
    floats = [0.1, 0.30000000000000004, 1 / 3, 12.971612345678912, 77.59461234567891, -1e-9, 5e-324 * 1e300,
              1797530000123.5, 2.5]
    v = {"a": floats, "b": {"c": [{"d": 1.25}, [0.2, [0.7]]]}, "i": 3, "t": True}
    w = to_dynamo(v)
    assert all(isinstance(x, Decimal) for x in w["a"]) and isinstance(w["b"]["c"][1][1][0], Decimal)
    assert w["t"] is True and w["i"] == 3 and not isinstance(w["i"], Decimal)
    back = from_dynamo(w)
    assert back == v and all(type(x) is float for x in back["a"])
    assert from_dynamo(Decimal("2")) == 2 and type(from_dynamo(Decimal("2.0"))) is int  # documented: no float type
    for bad in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError):
            to_dynamo({"x": [1.0, {"y": bad}]})
    with pytest.raises(TypeError):
        to_dynamo({"x": object()})


def test_round_trip_through_moto(aws):
    store = DynamoStore(TABLE, region=REGION)
    item = {"pk": "CELL#tdr1y0", "sk": "HZ#hz_tdr1y0_X", "lat": 12.971612345678912, "s": 1.0000000000000002,
            "members": [{"lat": 12.9716, "lon": 77.5946, "t_ms": 1797530000000}],
            "severity": {"grade": 2, "jolt": [3.14159, [0.1, 0.2]]}}
    store.put(item)
    assert store.get(item["pk"], item["sk"]) == item
    got = store.update(item["pk"], item["sk"], set_={"s": 0.1 + 0.2, "nested": {"x": [0.30000000000000004]}})
    assert got["s"] == 0.30000000000000004 and got["nested"] == {"x": [0.30000000000000004]}


# ---------------- pagination (pages are 1 MB on DynamoDB, which moto does not reproduce) ----------------
class _PagedTable:
    def __init__(self, items, page):
        self.items, self.page, self.calls = items, page, []

    def _op(self, **kw):
        self.calls.append(kw)
        start = kw.get("ExclusiveStartKey", {}).get("i", 0)
        out = {"Items": self.items[start:start + self.page]}
        if start + self.page < len(self.items):
            out["LastEvaluatedKey"] = {"i": start + self.page}
        return out

    query = scan = _op


def test_query_and_scan_follow_last_evaluated_key():
    items = [{"pk": "RUN#%03d" % i, "sk": "META", "n": Decimal(i)} for i in range(25)][::-1]
    store = DynamoStore.__new__(DynamoStore)
    store.table = _PagedTable(items, page=7)
    out = store.scan_prefix("RUN#")
    assert [it["n"] for it in out] == list(range(25))  # all pages, sorted by (pk, sk)
    assert len(store.table.calls) == 4 and all(c["ConsistentRead"] for c in store.table.calls)
    store.table = _PagedTable(items, page=10)
    assert len(store.query("X", "META")) == 25 and len(store.table.calls) == 3


def test_query_many_items_moto(aws):
    store = DynamoStore(TABLE, region=REGION)
    for i in range(120):
        store.put({"pk": "HZ#h", "sk": f"PASS#d#{i:03d}", "pad": "x" * 2000})
    assert [it["sk"] for it in store.query("HZ#h", "PASS#")] == [f"PASS#d#{i:03d}" for i in range(120)]
    assert len(store.scan_prefix("HZ#")) == 120


# ---------------- S3 specifics ----------------
def test_public_base_and_pub_prefix(aws):
    import boto3

    from sba.adapters.aws.s3_storage import S3Storage

    s = S3Storage(RAW_BUCKET, PUBLIC_BUCKET, region=REGION, public_base="https://d123.cloudfront.net/")
    assert s.public_url("pub/packs/blr/latest.json") == "https://d123.cloudfront.net/packs/blr/latest.json"
    s.put_bytes("pub/voice/en-IN/a_100_20.mp3", b"ID3", "audio/mpeg")
    head = boto3.client("s3", region_name=REGION).head_object(Bucket=PUBLIC_BUCKET, Key="voice/en-IN/a_100_20.mp3")
    assert head["ContentType"] == "audio/mpeg"
    s.put_bytes("raw/D1/chunk-00000.json.gz", b"\x1f\x8b", "application/gzip")
    head = boto3.client("s3", region_name=REGION).head_object(Bucket=RAW_BUCKET, Key="raw/D1/chunk-00000.json.gz")
    assert head["ContentType"] == "application/gzip"
    # objects in the raw bucket outside raw/ and derived/ are not storage keys
    boto3.client("s3", region_name=REGION).put_object(Bucket=RAW_BUCKET, Key="rawish/x", Body=b"")
    assert s.list("raw/") == ["raw/D1/chunk-00000.json.gz"]


# ---------------- factory + Lambda combination guard (STACK-LOCAL §8) ----------------
def _aws_env(monkeypatch, workflow="stepfunctions", arn=""):
    monkeypatch.setenv("SBA_STORAGE", "s3")
    monkeypatch.setenv("SBA_STORE", "dynamodb")
    monkeypatch.setenv("SBA_WORKFLOW", workflow)
    monkeypatch.setenv("SBA_BUCKET_RAW", RAW_BUCKET)
    monkeypatch.setenv("SBA_BUCKET_PUBLIC", PUBLIC_BUCKET)
    monkeypatch.setenv("SBA_TABLE", TABLE)
    monkeypatch.setenv("SBA_PIPELINE_ARN", arn)


def test_factory_picks_each_port_independently(aws, tmp_path, monkeypatch):
    from sba.adapters.aws.dynamo_store import DynamoStore
    from sba.adapters.aws.s3_storage import S3Storage
    from sba.adapters.aws.sfn_workflow import SfnWorkflow
    from sba.adapters.local.fs_storage import FsStorage
    from sba.adapters.local.inproc_workflow import InprocWorkflow
    from sba.adapters.local.sqlite_store import SqliteStore

    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "data" / "sba.db"))
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")  # the fake profile written by fake_aws_env
    _aws_env(monkeypatch, arn=create_state_machine())
    p = config.make_ports()
    assert isinstance(p.storage, S3Storage) and isinstance(p.store, DynamoStore)
    assert isinstance(p.workflow, SfnWorkflow) and p.workflow.kind == "stepfunctions"
    # a laptop mix: S3 storage, SQLite store, deferred workflow
    monkeypatch.setenv("SBA_STORE", "sqlite")
    monkeypatch.setenv("SBA_WORKFLOW", "deferred")
    p = config.make_ports()
    assert isinstance(p.storage, S3Storage) and isinstance(p.store, SqliteStore)
    assert isinstance(p.workflow, InprocWorkflow) and p.workflow.kind == "deferred"
    monkeypatch.setenv("SBA_STORAGE", "local")
    monkeypatch.setenv("SBA_STORE", "dynamodb")
    monkeypatch.setenv("SBA_WORKFLOW", "inproc")
    p = config.make_ports()
    assert isinstance(p.storage, FsStorage) and isinstance(p.store, DynamoStore) and p.workflow.kind == "inproc"


@pytest.mark.parametrize("var,val", [("SBA_STORAGE", "gcs"), ("SBA_STORE", "postgres"), ("SBA_WORKFLOW", "celery")])
def test_unknown_adapter_refused(monkeypatch, var, val):
    monkeypatch.setenv(var, val)
    with pytest.raises(ValueError, match=var):
        config.make_ports()


@pytest.mark.parametrize("combo,ok", [
    (("s3", "dynamodb", "stepfunctions"), True),
    (("s3", "dynamodb", "deferred"), True),
    (("s3", "dynamodb", "inproc"), False),
    (("local", "dynamodb", "stepfunctions"), False),
    (("s3", "sqlite", "stepfunctions"), False),
    (("local", "sqlite", "inproc"), False),
    (("local", "sqlite", "deferred"), False),
])
def test_lambda_combination_guard(monkeypatch, combo, ok):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "sba-detect")
    if ok:
        config.check_combination(*combo)
    else:
        with pytest.raises(RuntimeError, match="inside Lambda"):
            config.check_combination(*combo)
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    uses_aws = combo[0] == "s3" or combo[1] == "dynamodb" or combo[2] == "stepfunctions"
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    if uses_aws:  # on the laptop an AWS adapter needs exactly the winterhacks profile (CLAUDE.md)
        with pytest.raises(RuntimeError, match="winterhacks"):
            config.check_combination(*combo)
        monkeypatch.setenv("AWS_PROFILE", "default")
        with pytest.raises(RuntimeError, match="winterhacks"):
            config.check_combination(*combo)
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    config.check_combination(*combo)  # on the laptop any mix works
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    if uses_aws:
        with pytest.raises(RuntimeError):
            config.check_combination(*combo)


def test_lambda_guard_in_make_ports(aws, monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "sba-api")
    for k in ("SBA_STORAGE", "SBA_STORE", "SBA_WORKFLOW"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        config.make_ports()  # the all-local default is refused inside Lambda
    _aws_env(monkeypatch, workflow="deferred")
    assert config.make_ports().workflow.kind == "deferred"


def test_pipeline_lambda_ports_need_no_pipeline_arn(aws, monkeypatch):
    """The step Lambdas get SBA_WORKFLOW=stepfunctions but no SBA_PIPELINE_ARN (compute_stack.py base_env)."""
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "sba-detect")
    _aws_env(monkeypatch, workflow="stepfunctions", arn="")
    p = config.make_ports()
    assert p.workflow.kind == "stepfunctions"
    with pytest.raises(ValueError, match="SBA_PIPELINE_ARN"):
        p.workflow.start("x-a1", {"drive_id": "x"})


# ---------------- passcode from SSM ----------------
def test_passcode_from_ssm_cached(aws, monkeypatch):
    import boto3

    ssm = boto3.client("ssm", region_name=REGION)
    ssm.put_parameter(Name="/sba/write-passcode", Value="from-ssm", Type="SecureString")
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "from-env")
    config.reset_passcode_cache()
    assert config.write_passcode() == "from-env"
    monkeypatch.setenv("SBA_PASSCODE_PARAM", "/sba/write-passcode")
    try:
        assert config.write_passcode() == "from-ssm"
        ssm.put_parameter(Name="/sba/write-passcode", Value="rotated", Type="SecureString", Overwrite=True)
        assert config.write_passcode() == "from-ssm"  # read once per cold start
        config.reset_passcode_cache()
        assert config.write_passcode() == "rotated"
    finally:
        config.reset_passcode_cache()


# ---------------- API Gateway payload v2 shim over the AWS ports ----------------
DRIVE_ID = "01JF0000000000000000000000"


def _event(method, path, body=None, headers=None, b64=False):
    ev = {"version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": "",
          "headers": {"content-type": "application/json", **(headers or {})},
          "requestContext": {"http": {"method": method, "path": path}, "stage": "$default"},
          "isBase64Encoded": b64}
    if body is not None:
        raw = json.dumps(body).encode()
        ev["body"] = base64.b64encode(raw).decode() if b64 else raw.decode()
    return ev


def _body(r):
    """The response body as API Gateway sends it on (it decodes isBase64Encoded bodies)."""
    raw = base64.b64decode(r["body"]) if r.get("isBase64Encoded") else r["body"].encode()
    return json.loads(raw)


@pytest.fixture
def lambda_env(aws, monkeypatch):
    import boto3

    from sba.api import routes

    boto3.client("ssm", region_name=REGION).put_parameter(Name="/sba/write-passcode", Value="pw-ssm",
                                                          Type="SecureString")
    _aws_env(monkeypatch, workflow="deferred")
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "sba-api")
    monkeypatch.setenv("SBA_PASSCODE_PARAM", "/sba/write-passcode")
    monkeypatch.delenv("SBA_WRITE_PASSCODE", raising=False)
    routes._ports_cache.clear()
    config.reset_passcode_cache()
    yield
    routes._ports_cache.clear()
    config.reset_passcode_cache()


def test_lambda_health(lambda_env):
    from sba.api.lambda_http import handler

    r = handler(_event("GET", "/v1/health"))
    assert r["statusCode"] == 200
    body = _body(r)
    assert body["ok"] is True
    assert body["adapters"] == {"storage": "s3", "store": "dynamodb", "workflow": "deferred"}


def test_lambda_passcode_guarded_put(lambda_env):
    import boto3

    from sba.api.lambda_http import handler

    rec = {"schema": "sba.drive/1", "drive_id": DRIVE_ID, "started_at": 1797530000000, "provenance": "SIMULATED"}
    assert handler(_event("PUT", f"/v1/drives/{DRIVE_ID}", rec))["statusCode"] == 401
    bad = handler(_event("PUT", f"/v1/drives/{DRIVE_ID}", rec, {"x-sba-passcode": "pw-env"}))
    assert bad["statusCode"] == 401 and _body(bad)["error"]["code"] == "bad_passcode"
    ok = handler(_event("PUT", f"/v1/drives/{DRIVE_ID}", rec, {"X-Sba-Passcode": "pw-ssm"}, b64=True))
    assert ok["statusCode"] == 201, ok
    assert _body(ok) == {"drive_id": DRIVE_ID, "chunk_prefix": f"raw/{DRIVE_ID}/"}
    again = handler(_event("PUT", f"/v1/drives/{DRIVE_ID}", rec, {"x-sba-passcode": "pw-ssm"}))
    assert again["statusCode"] == 200
    # the record went to S3 and the Drive item to DynamoDB
    obj = boto3.client("s3", region_name=REGION).get_object(Bucket=RAW_BUCKET, Key=f"raw/{DRIVE_ID}/drive.json")
    assert json.loads(obj["Body"].read())["drive_id"] == DRIVE_ID
    assert DynamoStore(TABLE, region=REGION).get(f"DRIVE#{DRIVE_ID}", "META")["status"] == "uploading"
    # the chunk URL is an S3 presigned PUT, not the local blob route
    u = handler(_event("POST", f"/v1/drives/{DRIVE_ID}/chunks/0/url", {"content_type": "application/gzip"},
                       {"x-sba-passcode": "pw-ssm"}))
    url = _body(u)
    assert u["statusCode"] == 200 and url["url"].startswith(f"https://{RAW_BUCKET}.s3.{REGION}.amazonaws.com/")
    assert url["headers"] == {"Content-Type": "application/gzip"}
