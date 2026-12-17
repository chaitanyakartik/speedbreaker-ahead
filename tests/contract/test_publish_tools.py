"""tools/publish_static.py and tools/voice_aws.py under moto (and locally): content types, keys, the SIMULATED
refusal, the CloudFront invalidation (botocore Stubber), the profile guard."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from aws_helpers import (ACCOUNT, PUBLIC_BUCKET, RAW_BUCKET, REGION, TABLE, create_resources,  # noqa: E402
                         fake_aws_env, restore_environ)
from pipeline_helpers import fake_ports  # noqa: E402

import aws_guard  # noqa: E402
import publish_static  # noqa: E402
import voice_aws  # noqa: E402

REAL_METRICS = {"provenance": "real", "params_hash": "sha256:x", "n_drives": 2,
                "headline": {"precision": {"k": 3, "n": 4}, "recall": {"k": 3, "n": 5}},
                "per_drive": [{"drive_id": "01JF", "rate_hz": 59.5}]}


@pytest.fixture(autouse=True)
def _restore_environ():
    yield from restore_environ()


@pytest.fixture
def moto_env(tmp_path, monkeypatch):
    from moto import mock_aws

    fake_aws_env(monkeypatch, tmp_path, profile=True)
    env = tmp_path / ".env.aws"
    env.write_text(f"SBA_BUCKET_RAW={RAW_BUCKET}\nSBA_BUCKET_PUBLIC={PUBLIC_BUCKET}\nSBA_TABLE={TABLE}\n"
                   "SBA_CLOUDFRONT_DOMAIN=d111.cloudfront.net\n")
    monkeypatch.setattr(aws_guard, "ENV_AWS", env)
    with mock_aws():
        create_resources()
        yield tmp_path


def _results(root: Path, metrics=REAL_METRICS):
    rp = root / "replay"
    (rp / "01JFA").mkdir(parents=True)
    (rp / "01JFA" / "eval.json").write_text('{"tp": 3}')
    (rp / "01JFA" / "trace.csv").write_text("t,a\n")
    (rp / "01JFA" / "clip.mp4").write_bytes(b"\x00\x00")
    (rp / "01JFA" / "bad name.json").write_text("{}")
    m = root / "metrics.json"
    m.write_text(json.dumps(metrics) if isinstance(metrics, dict) else metrics)
    return rp, m


def _ct(key, bucket=PUBLIC_BUCKET):
    import boto3

    return boto3.client("s3", region_name=REGION).head_object(Bucket=bucket, Key=key)["ContentType"]


def _stub_cloudfront():
    import boto3
    from botocore.stub import Stubber

    cf = boto3.client("cloudfront", region_name="us-east-1")
    stub = Stubber(cf)
    stub.add_response("list_distributions", {"DistributionList": {
        "Marker": "", "MaxItems": 100, "IsTruncated": False, "Quantity": 2,
        "Items": [_dist("E1", "d999.cloudfront.net"), _dist("E2", "d111.cloudfront.net")]}})
    stub.add_response("create_invalidation", {"Location": "x", "Invalidation": {
        "Id": "I123", "Status": "InProgress", "CreateTime": "2026-12-19T04:00:00Z",
        "InvalidationBatch": {"Paths": {"Quantity": 1, "Items": ["/replay/*"]}, "CallerReference": "r"}}},
        {"DistributionId": "E2", "InvalidationBatch": {"Paths": {"Quantity": 1, "Items": ["/replay/*"]},
                                                        "CallerReference": stub_any()}})
    stub.activate()
    return cf, stub


def stub_any():
    from botocore.stub import ANY

    return ANY


def _dist(i, domain):
    return {"Id": i, "ARN": f"arn:aws:cloudfront::{ACCOUNT}:distribution/{i}", "ETag": "e", "Status": "Deployed",
            "LastModifiedTime": "2026-12-19T04:00:00Z", "DomainName": domain, "Aliases": {"Quantity": 0},
            "Origins": {"Quantity": 1, "Items": [{"Id": "o", "DomainName": "b.s3.amazonaws.com"}]},
            "DefaultCacheBehavior": {"TargetOriginId": "o", "ViewerProtocolPolicy": "allow-all"},
            "CacheBehaviors": {"Quantity": 0}, "CustomErrorResponses": {"Quantity": 0}, "Comment": "",
            "PriceClass": "PriceClass_200", "Enabled": True,
            "ViewerCertificate": {}, "Restrictions": {"GeoRestriction": {"RestrictionType": "none", "Quantity": 0}},
            "WebACLId": "", "HttpVersion": "http2", "IsIPV6Enabled": True, "Staging": False}


def test_publish_static_aws(moto_env, capsys):
    from sba.adapters.aws.dynamo_store import DynamoStore

    rp, m = _results(moto_env)
    cf, stub = _stub_cloudfront()
    rc = publish_static.main(["--target", "aws", "--replay-dir", str(rp), "--metrics", str(m)], cloudfront=cf)
    assert rc == 0
    stub.assert_no_pending_responses()
    assert _ct("replay/01JFA/eval.json") == "application/json"
    assert _ct("replay/01JFA/trace.csv") == "text/csv" and _ct("replay/01JFA/clip.mp4") == "video/mp4"
    it = DynamoStore(TABLE, region=REGION).get("EVAL#latest", "META")
    assert it["headline"] == REAL_METRICS["headline"] and it["provenance"] == "real"
    assert it["per_drive"][0]["rate_hz"] == 59.5
    out = capsys.readouterr().out
    assert "skipped 01JFA/bad name.json" in out and "invalidation I123" in out


def test_publish_static_local_serves_eval(tmp_path, monkeypatch):
    from sba.api import routes

    rp, m = _results(tmp_path)
    ports = fake_ports(tmp_path / "data")
    assert publish_static.main(["--replay-dir", str(rp), "--metrics", str(m)], ports=ports) == 0
    assert ports.storage.get_bytes("pub/replay/01JFA/eval.json") == b'{"tp": 3}'
    st, _, body = routes.handle("GET", "/v1/eval/latest", ports=ports)
    assert st == 200 and json.loads(body)["headline"] == REAL_METRICS["headline"]


@pytest.mark.parametrize("metrics", [
    {**REAL_METRICS, "provenance": "SIMULATED"},
    {**REAL_METRICS, "provenance": None},
    {**REAL_METRICS, "per_drive": [{"drive_id": "x", "provenance": "SIMULATED"}]},
    {**REAL_METRICS, "per_drive": [{"drive_id": "x", "simulated": True}]},
])
def test_publish_static_refuses_simulated(tmp_path, metrics, capsys):
    rp, m = _results(tmp_path, metrics)
    ports = fake_ports(tmp_path / "data")
    assert publish_static.main(["--replay-dir", str(rp), "--metrics", str(m)], ports=ports) == 2
    assert "refusing" in capsys.readouterr().err
    assert ports.store.get("EVAL#latest", "META") is None
    assert ports.storage.list("pub/replay/") == []  # nothing at all is published


def test_publish_static_non_finite_and_size(tmp_path, capsys):
    rp, m = _results(tmp_path, '{"provenance": "real", "headline": {"precision": NaN}}')
    ports = fake_ports(tmp_path / "data")
    assert publish_static.main(["--replay-dir", str(rp), "--metrics", str(m)], ports=ports) == 0
    assert ports.store.get("EVAL#latest", "META")["headline"] == {"precision": None}
    assert "metrics.headline.precision was not a finite number" in capsys.readouterr().out
    m.write_text(json.dumps({**REAL_METRICS, "per_drive": [{"pad": "x" * 400_000}]}))
    assert publish_static.main(["--replay-dir", str(rp), "--metrics", str(m)], ports=ports) == 2


def test_publish_static_guard_and_dry_run(tmp_path, monkeypatch, capsys):
    rp, m = _results(tmp_path)
    monkeypatch.setenv("AWS_PROFILE", "default")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    with pytest.raises(SystemExit) as e:
        publish_static.main(["--target", "aws", "--dry-run", "--replay-dir", str(rp), "--metrics", str(m)])
    assert e.value.code == 2
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setattr(aws_guard, "ENV_AWS", tmp_path / "none")
    monkeypatch.setattr(aws_guard, "aws_ports", lambda *a: pytest.fail("dry run opened AWS ports"))
    assert publish_static.main(["--target", "aws", "--dry-run", "--replay-dir", str(rp), "--metrics", str(m)]) == 0
    out = capsys.readouterr().out
    assert "would put pub/replay/01JFA/clip.mp4 (video/mp4" in out and "would write EVAL#latest" in out
    assert "would invalidate /replay/*" in out
    empty = tmp_path / "empty"
    assert publish_static.main(["--replay-dir", str(empty), "--metrics", str(empty / "m.json")]) == 0
    assert "nothing to publish" in capsys.readouterr().out


# ---------------- voice_aws ----------------
def _voice(root: Path, engine="polly-neural", missing=False):
    v = root / "public" / "voice"
    (v / "en-IN").mkdir(parents=True)
    clips = []
    for cid in ("a_100_20", "d_warnings_on"):
        if not (missing and cid == "d_warnings_on"):
            (v / "en-IN" / f"{cid}.mp3").write_bytes(b"ID3")
        clips.append({"id": cid, "file": f"voice/en-IN/{cid}.mp3", "mime": "audio/mpeg"})
    (v / "manifest.json").write_text(json.dumps({"schema": "sba.voice/1", "engine": engine, "clips": clips}))
    (v / ".DS_Store").write_bytes(b"x")
    return v


def test_voice_aws_uploads_with_types(moto_env, capsys):
    v = _voice(moto_env)
    assert voice_aws.main(["--voice-dir", str(v)]) == 0
    assert _ct("voice/en-IN/a_100_20.mp3") == "audio/mpeg" and _ct("voice/manifest.json") == "application/json"
    import boto3

    keys = [o["Key"] for o in boto3.client("s3", region_name=REGION).list_objects_v2(
        Bucket=PUBLIC_BUCKET)["Contents"]]
    assert sorted(keys) == ["voice/en-IN/a_100_20.mp3", "voice/en-IN/d_warnings_on.mp3", "voice/manifest.json"]
    assert "uploaded 3 file(s)" in capsys.readouterr().out


def test_voice_aws_manifest_last_and_refusals(tmp_path, monkeypatch, capsys):
    v = _voice(tmp_path)
    files = voice_aws.plan(v)
    assert files[-1][1] == "pub/voice/manifest.json" and [f[2] for f in files] == ["audio/mpeg"] * 2 + [
        "application/json"]
    say = _voice(tmp_path / "say", engine="macos-say")
    with pytest.raises(voice_aws.Refused):
        voice_aws.plan(say)
    assert len(voice_aws.plan(say, allow_say=True)) == 3
    with pytest.raises(voice_aws.Refused, match="missing locally"):
        voice_aws.plan(_voice(tmp_path / "m", missing=True))
    with pytest.raises(voice_aws.Refused, match="clips-polly"):
        voice_aws.plan(tmp_path / "nothing")
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.delenv("AWS_REGION", raising=False)
    with pytest.raises(SystemExit):
        voice_aws.main(["--voice-dir", str(v), "--dry-run"])
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setattr(aws_guard, "ENV_AWS", tmp_path / "none")
    assert voice_aws.main(["--voice-dir", str(v), "--dry-run"]) == 0
    assert "would put pub/voice/manifest.json (application/json" in capsys.readouterr().out
