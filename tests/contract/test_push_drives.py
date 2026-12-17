"""tools/push_drives.py, never against AWS: (1) through the local FastAPI app (TestClient); (2) through the Lambda
payload-v2 shim over S3 + DynamoDB in moto, where the chunk URL is a real S3 presigned URL and the fake HTTP layer
performs the PUT into moto's bucket (checking the passcode is never sent to S3)."""
import base64
import json
import sys
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from aws_helpers import (PUBLIC_BUCKET, RAW_BUCKET, REGION, TABLE, create_resources,  # noqa: E402
                         fake_aws_env, restore_environ)
from fake_drives import straight_drive  # noqa: E402
from pipeline_helpers import fake_detect_drive, fake_ports, ingest  # noqa: E402

import aws_guard  # noqa: E402
import push_drives  # noqa: E402
from sba.api import routes  # noqa: E402
from sba.pipeline import steps as S  # noqa: E402

T0 = 1_797_530_000_000
H = 3_600_000
BASE = "https://sba.example.test/v1"


@pytest.fixture(autouse=True)
def _restore_environ():
    yield from restore_environ()


@pytest.fixture
def source(tmp_path, monkeypatch):
    """The laptop: three SIMULATED drives on local disk, written out of order."""
    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)
    ports = fake_ports(tmp_path / "laptop")
    drives = [straight_drive(T0 + k * H, tag=k + 1) for k in (2, 0, 1)]
    for d in drives:
        ingest(ports, *d)
    return ports, sorted(d[0]["drive_id"] for d in drives)


@pytest.fixture
def profile(monkeypatch, tmp_path):
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setattr(aws_guard, "ENV_AWS", tmp_path / "no-env-aws")
    monkeypatch.setenv("SBA_PUSH_PASSCODE", "pw")
    routes._ports_cache.clear()
    yield
    routes._ports_cache.clear()


class ClientHttp:
    """push_drives' HTTP layer over the local FastAPI app."""

    def __init__(self, client):
        self.client, self.calls = client, []

    def request(self, method, url, headers, body=None):
        u = urllib.parse.urlsplit(url)
        assert u.scheme == "https" and u.netloc == "sba.example.test"
        self.calls.append((method, u.path))
        r = self.client.request(method, u.path, headers=headers, content=body)
        return r.status_code, r.content


def test_push_through_local_api(source, profile, tmp_path, monkeypatch, capsys):
    from fastapi.testclient import TestClient

    from sba.api import local_server

    src, ids = source
    target = tmp_path / "deployed"
    monkeypatch.setenv("SBA_DATA_DIR", str(target))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(target / "sba.db"))
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "pw")
    monkeypatch.setenv("SBA_WORKFLOW", "inproc")
    monkeypatch.setenv("SBA_WORKFLOW_SYNC", "1")
    http = ClientHttp(TestClient(local_server.app))
    argv = ["--api-base", BASE, "--include-simulated", "--poll-s", "0"]
    assert push_drives.main(argv, http=http, storage=src.storage) == 0
    out = capsys.readouterr().out
    assert out.count("SUCCEEDED") == 3 and "pushed 3 drive(s)" in out
    # started_at order, one at a time: each drive's complete comes after the previous drive's run ended
    completes = [p.split("/")[3] for m, p in http.calls if p.endswith("/complete")]
    assert completes == ids
    assert [p for m, p in http.calls if m == "PUT" and "_blob" in p] == \
        [f"/v1/_blob/raw/{i}/chunk-00000.json.gz" for i in ids]
    dep = fake_ports(target)
    for i in ids:
        assert dep.store.get(f"DRIVE#{i}", "META")["status"] == "done"
        assert dep.storage.get_bytes(f"raw/{i}/chunk-00000.json.gz") == src.storage.get_bytes(
            f"raw/{i}/chunk-00000.json.gz")
    # again: everything is done, nothing re-uploaded
    http.calls.clear()
    assert push_drives.main(argv, http=http, storage=src.storage) == 0
    assert all(m == "GET" for m, _ in http.calls) and "already done" in capsys.readouterr().out


def test_only_and_simulated_skip(source, profile, capsys):
    src, ids = source
    assert push_drives.main(["--dry-run", "--api-base", BASE], storage=src.storage) == 0
    out = capsys.readouterr().out
    assert out.count("skipped (simulated)") == 3 and "would push" not in out
    assert push_drives.main(["--dry-run", "--include-simulated", "--only", ids[1], "--api-base", BASE],
                            storage=src.storage) == 0
    out = capsys.readouterr().out
    assert out.count("would push") == 1 and ids[1] in out


def test_refusals(source, monkeypatch, tmp_path, capsys):
    src, _ = source
    monkeypatch.setenv("AWS_PROFILE", "default")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    with pytest.raises(SystemExit) as e:
        push_drives.main(["--dry-run"], storage=src.storage)
    assert e.value.code == 2
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setattr(aws_guard, "ENV_AWS", tmp_path / "none")
    monkeypatch.delenv("SBA_PUSH_PASSCODE", raising=False)
    monkeypatch.delenv("SBA_WRITE_PASSCODE", raising=False)
    monkeypatch.delenv("SBA_API_BASE_URL", raising=False)
    assert push_drives.main(["--include-simulated"], storage=src.storage) == 2  # no https API base
    assert push_drives.main(["--include-simulated", "--api-base", BASE], storage=src.storage) == 2  # no passcode
    assert "SBA_PUSH_PASSCODE" in capsys.readouterr().err


def test_never_sends_passcode_to_s3_and_refuses_http():
    sent = []

    class H:
        def request(self, method, url, headers, body=None):
            sent.append((url, dict(headers)))
            return 200, b""

    p = push_drives.Pusher(BASE, "pw", H())
    p._put_chunk({"url": "https://b.s3.ap-south-1.amazonaws.com/raw/x?X-Amz-Signature=1",
                  "headers": {"Content-Type": "application/gzip"}}, b"\x1f\x8b")
    p._put_chunk({"url": "/v1/_blob/raw/x", "headers": {"Content-Type": "application/gzip"}}, b"\x1f\x8b")
    assert sent[0][1] == {"Content-Type": "application/gzip"}
    assert sent[1] == ("https://sba.example.test/v1/_blob/raw/x",
                       {"Content-Type": "application/gzip", "x-sba-passcode": "pw"})
    with pytest.raises(push_drives.PushError):
        p._put_chunk({"url": "http://evil/x", "headers": {}}, b"")


# ---------------- through the Lambda shim on S3 + DynamoDB (moto) ----------------
class LambdaHttp:
    """API calls -> payload-v2 events into sba.api.lambda_http.handler; presigned PUTs -> moto S3."""

    def __init__(self):
        import boto3

        self.s3 = boto3.client("s3", region_name=REGION)
        self.s3_puts = []

    def request(self, method, url, headers, body=None):
        from sba.api.lambda_http import handler

        u = urllib.parse.urlsplit(url)
        if u.netloc.endswith(".amazonaws.com"):
            assert "x-sba-passcode" not in {k.lower() for k in headers}, "passcode sent to S3"
            q = urllib.parse.parse_qs(u.query)
            assert "X-Amz-Signature" in q and u.netloc == f"{RAW_BUCKET}.s3.{REGION}.amazonaws.com"
            assert headers == {"Content-Type": "application/gzip"}
            self.s3.put_object(Bucket=RAW_BUCKET, Key=u.path.lstrip("/"), Body=body,
                               ContentType=headers["Content-Type"])
            self.s3_puts.append(u.path)
            return 200, b""
        ev = {"version": "2.0", "rawPath": u.path, "headers": headers,
              "requestContext": {"http": {"method": method, "path": u.path}}, "isBase64Encoded": False}
        if body is not None:
            ev["body"] = body.decode()
        r = handler(ev)
        out = base64.b64decode(r["body"]) if r.get("isBase64Encoded") else r["body"].encode()
        return r["statusCode"], out


def test_push_through_lambda_shim_on_moto(source, profile, tmp_path, monkeypatch, capsys):
    from moto import mock_aws

    from sba.adapters.aws.dynamo_store import DynamoStore

    src, ids = source
    fake_aws_env(monkeypatch, tmp_path, profile=True)
    with mock_aws():
        create_resources()
        for k, v in {"SBA_STORAGE": "s3", "SBA_STORE": "dynamodb", "SBA_WORKFLOW": "inproc",
                     "SBA_WORKFLOW_SYNC": "1", "SBA_BUCKET_RAW": RAW_BUCKET, "SBA_BUCKET_PUBLIC": PUBLIC_BUCKET,
                     "SBA_TABLE": TABLE, "SBA_WRITE_PASSCODE": "pw"}.items():
            monkeypatch.setenv(k, v)
        routes._ports_cache.clear()
        http = LambdaHttp()
        assert push_drives.main(["--api-base", BASE, "--include-simulated", "--poll-s", "0"], http=http,
                                storage=src.storage) == 0
        assert http.s3_puts == [f"/raw/{i}/chunk-00000.json.gz" for i in ids]
        store = DynamoStore(TABLE, region=REGION)
        assert [store.get(f"DRIVE#{i}", "META")["status"] for i in ids] == ["done"] * 3
        assert any(it["sk"].startswith("HZ#") for it in store.scan_prefix("CELL#"))
        # a failed run stops the push and needs --retry-failed
        store.update(f"DRIVE#{ids[0]}", "META", set_={"status": "failed", "error": "x"})
        assert push_drives.main(["--api-base", BASE, "--include-simulated", "--poll-s", "0", "--only", ids[0]],
                                http=http, storage=src.storage) == 1
        assert "--retry-failed" in capsys.readouterr().err
        assert push_drives.main(["--api-base", BASE, "--include-simulated", "--poll-s", "0", "--only", ids[0],
                                 "--retry-failed"], http=http, storage=src.storage) == 0
        assert store.get(f"DRIVE#{ids[0]}", "META")["run_id"] == f"{ids[0]}-a2"
