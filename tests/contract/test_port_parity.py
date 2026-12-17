"""ONE suite, run against both the local adapters (disk, SQLite) and the AWS adapters (S3, DynamoDB under moto):
every StorageAdapter / HazardStore method must behave the same observable way (STACK-LOCAL §5, §12)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aws_helpers import PUBLIC_BUCKET, RAW_BUCKET, REGION, TABLE, create_resources, fake_aws_env  # noqa: E402

from sba.ports import ConflictError  # noqa: E402


@pytest.fixture(params=["local", "aws"])
def backend(request, tmp_path, monkeypatch):
    if request.param == "local":
        from sba.adapters.local.fs_storage import FsStorage
        from sba.adapters.local.sqlite_store import SqliteStore

        store = SqliteStore(tmp_path / "sba.db")
        yield request.param, FsStorage(tmp_path), store
        store.close()
        return
    from moto import mock_aws

    fake_aws_env(monkeypatch, tmp_path)
    with mock_aws():
        create_resources()
        from sba.adapters.aws.dynamo_store import DynamoStore
        from sba.adapters.aws.s3_storage import S3Storage

        yield request.param, S3Storage(RAW_BUCKET, PUBLIC_BUCKET, region=REGION), DynamoStore(TABLE, region=REGION)


@pytest.fixture
def storage(backend):
    return backend[1]


@pytest.fixture
def store(backend):
    return backend[2]


# ---------------- StorageAdapter ----------------
def test_put_get_roundtrip(storage):
    storage.put_bytes("raw/D1/drive.json", b'{"a":1}', "application/json")
    storage.put_bytes("pub/packs/blr/latest.json", b"{}", "application/json")
    assert storage.get_bytes("raw/D1/drive.json") == b'{"a":1}'
    assert storage.get_bytes("pub/packs/blr/latest.json") == b"{}"
    storage.put_bytes("raw/D1/drive.json", b"v2", "application/json")  # overwrite
    assert storage.get_bytes("raw/D1/drive.json") == b"v2"


def test_missing_key_raises_keyerror(storage):
    with pytest.raises(KeyError):
        storage.get_bytes("raw/D1/nope.json")
    with pytest.raises(KeyError):
        storage.get_bytes("pub/voice/nope.mp3")


@pytest.mark.parametrize("bad", ["../etc/passwd", "raw/../x", "tmp/x", "raw//x", "raw/x/", "raw/x y", "", "pub"])
def test_bad_keys_refused(storage, bad):
    with pytest.raises(ValueError):
        storage.put_bytes(bad, b"x", "text/plain")
    with pytest.raises(ValueError):
        storage.get_bytes(bad)
    assert storage.exists(bad) is False


def test_exists(storage):
    assert not storage.exists("derived/D1/track.json")
    storage.put_bytes("derived/D1/track.json", b"{}", "application/json")
    assert storage.exists("derived/D1/track.json")
    assert not storage.exists("derived/D1/track")  # a prefix is not a key


def test_list_is_a_sorted_key_prefix(storage):
    for k in ["raw/D1/chunk-00002.json.gz", "raw/D1/chunk-00000.json.gz", "raw/D1/drive.json",
              "raw/D10/chunk-00000.json.gz", "derived/D1/track.json", "pub/voice/en-IN/a.mp3",
              "pub/voice/manifest.json", "pub/packs/blr/latest.json"]:
        storage.put_bytes(k, b"x", "application/octet-stream")
    assert storage.list("raw/D1/chunk-") == ["raw/D1/chunk-00000.json.gz", "raw/D1/chunk-00002.json.gz"]
    assert storage.list("raw/D1/") == ["raw/D1/chunk-00000.json.gz", "raw/D1/chunk-00002.json.gz",
                                       "raw/D1/drive.json"]
    assert storage.list("raw/D1") == ["raw/D1/chunk-00000.json.gz", "raw/D1/chunk-00002.json.gz",
                                      "raw/D1/drive.json", "raw/D10/chunk-00000.json.gz"]
    assert storage.list("derived/") == ["derived/D1/track.json"]
    assert storage.list("pub/voice/") == ["pub/voice/en-IN/a.mp3", "pub/voice/manifest.json"]
    assert storage.list("raw/none/") == []
    with pytest.raises(ValueError):
        storage.list("other/")


def test_pub_and_raw_namespaces_are_separate(storage):
    storage.put_bytes("pub/replay/D1/eval.json", b"p", "application/json")
    assert not storage.exists("raw/replay/D1/eval.json")
    assert storage.list("raw/") == []


def test_presign_shape(backend, storage):
    out = storage.presign_put("raw/D1/chunk-00000.json.gz", "application/gzip")
    assert set(out) == {"url", "headers", "expires_in"}
    assert out["headers"] == {"Content-Type": "application/gzip"} and out["expires_in"] == 900
    assert storage.presign_put("raw/D1/chunk-00000.json.gz", "application/gzip", 60)["expires_in"] == 60
    if backend[0] == "aws":
        assert out["url"].startswith(f"https://{RAW_BUCKET}.s3.{REGION}.amazonaws.com/raw/D1/chunk-00000.json.gz?")
        assert "X-Amz-Signature=" in out["url"] and "X-Amz-Expires=900" in out["url"]
    else:
        assert out["url"] == "/v1/_blob/raw/D1/chunk-00000.json.gz"
    with pytest.raises(ValueError):
        storage.presign_put("../x", "application/gzip")


def test_public_url(storage):
    assert storage.public_url("pub/packs/blr/latest.json") == "/packs/blr/latest.json"
    with pytest.raises(ValueError):
        storage.public_url("raw/D1/drive.json")


# ---------------- HazardStore ----------------
NESTED = {"pk": "CELL#tdr1y0", "sk": "HZ#hz_tdr1y0_X", "lat": 12.971612345678, "lon": 77.594612345678, "s": 2.5,
          "n_hit": 3, "ever_confirmed": True, "gone": False, "note": None, "class": "breaker", "status": "active",
          "severity": {"grade": 2, "jolt": 3.14159, "nums": [0.1, 2.5, -7.25, 1e-9, 12345678.875]},
          "members": [{"det_id": "a:0", "t_ms": 1797530000000, "lat": 12.9716, "heading_deg": 90.5},
                      {"det_id": "a:1", "t_ms": 1797530000123, "lat": -0.000001, "heading_deg": 359.9}],
          "empty_list": [], "empty_map": {}, "text": "ಬೆಂಗಳೂರು"}


def test_get_missing_is_none(store):
    assert store.get("DRIVE#x", "META") is None


def test_put_get_roundtrip_nested(store):
    assert store.put(dict(NESTED)) is True
    assert store.get(NESTED["pk"], NESTED["sk"]) == NESTED


def test_put_replaces_whole_item(store):
    store.put({"pk": "A", "sk": "1", "x": 1, "y": 2})
    store.put({"pk": "A", "sk": "1", "x": 3})
    assert store.get("A", "1") == {"pk": "A", "sk": "1", "x": 3}


def test_put_if_absent(store):
    assert store.put({"pk": "RUN#r", "sk": "META", "status": "RUNNING"}, if_absent=True) is True
    assert store.put({"pk": "RUN#r", "sk": "META", "status": "OTHER"}, if_absent=True) is False
    assert store.get("RUN#r", "META")["status"] == "RUNNING"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
def test_non_finite_refused(store, bad):
    with pytest.raises(ValueError):
        store.put({"pk": "A", "sk": "1", "x": bad})
    with pytest.raises(ValueError):
        store.put({"pk": "A", "sk": "2", "x": {"y": [1.0, bad]}})
    with pytest.raises(ValueError):
        store.update("A", "3", set_={"x": bad})
    assert store.get("A", "1") is None and store.get("A", "2") is None


def test_update_creates_merges_and_bumps_version(store):
    it = store.update("DRIVE#d", "META", set_={"status": "uploading", "schema": "sba.drive/1"})
    assert it == {"pk": "DRIVE#d", "sk": "META", "status": "uploading", "schema": "sba.drive/1", "version": 1}
    it = store.update("DRIVE#d", "META", set_={"status": "done", "summary": {"hits": 2, "s": 1.5}, "error": None})
    assert it == {"pk": "DRIVE#d", "sk": "META", "status": "done", "schema": "sba.drive/1",
                  "summary": {"hits": 2, "s": 1.5}, "error": None, "version": 2}
    assert store.get("DRIVE#d", "META") == it
    # pk/sk/version in set_ are ignored (the version is the store's)
    it = store.update("DRIVE#d", "META", set_={"pk": "X", "sk": "Y", "version": 99, "n": 1})
    assert it["pk"] == "DRIVE#d" and it["sk"] == "META" and it["version"] == 3 and it["n"] == 1
    # an empty set_ only bumps the version
    assert store.update("DRIVE#d", "META", set_={})["version"] == 4


def test_update_expected_version(store):
    with pytest.raises(ConflictError):
        store.update("H", "1", set_={"a": 1}, expected_version=1)  # missing item has version 0
    assert store.get("H", "1") is None
    assert store.update("H", "1", set_={"a": 1}, expected_version=0)["version"] == 1
    assert store.update("H", "1", set_={"a": 2}, expected_version=1)["version"] == 2
    with pytest.raises(ConflictError):
        store.update("H", "1", set_={"a": 3}, expected_version=1)
    assert store.get("H", "1")["a"] == 2
    # an item written by put without a version counts as version 0
    store.put({"pk": "H", "sk": "2", "a": 1})
    with pytest.raises(ConflictError):
        store.update("H", "2", set_={"a": 2}, expected_version=1)
    assert store.update("H", "2", set_={"a": 2}, expected_version=0)["version"] == 1
    # put with an explicit version (hazard_item) is honoured by the next conditional update
    store.put({"pk": "H", "sk": "3", "a": 1, "version": 5})
    assert store.update("H", "3", set_={"a": 2}, expected_version=5)["version"] == 6


def test_delete(store):
    store.put({"pk": "A", "sk": "1"})
    store.delete("A", "1")
    assert store.get("A", "1") is None
    store.delete("A", "1")  # deleting a missing item is fine


def test_query_prefix_sorted(store):
    for sk in ["PASS#d2#001", "PASS#d1#002", "PASS#d1#000", "META", "PASS#d10#000"]:
        store.put({"pk": "HZ#h", "sk": sk, "v": sk})
    store.put({"pk": "HZ#h2", "sk": "PASS#d1#000"})
    assert [i["sk"] for i in store.query("HZ#h", "PASS#")] == ["PASS#d1#000", "PASS#d1#002", "PASS#d10#000",
                                                               "PASS#d2#001"]
    assert [i["sk"] for i in store.query("HZ#h", "PASS#d1#")] == ["PASS#d1#000", "PASS#d1#002"]
    assert [i["sk"] for i in store.query("HZ#h")] == ["META", "PASS#d1#000", "PASS#d1#002", "PASS#d10#000",
                                                      "PASS#d2#001"]
    assert store.query("HZ#none", "PASS#") == []
    assert store.query("HZ#h", "PASS#d1#000")[0] == {"pk": "HZ#h", "sk": "PASS#d1#000", "v": "PASS#d1#000"}


def test_scan_prefix_sorted(store):
    store.put({"pk": "RUN#b", "sk": "META", "status": "RUNNING"})
    store.put({"pk": "RUN#a", "sk": "META", "status": "SUCCEEDED"})
    store.put({"pk": "DRIVE#a", "sk": "META"})
    store.put({"pk": "CELL#x", "sk": "HZ#2"})
    store.put({"pk": "CELL#x", "sk": "HZ#1"})
    assert [(i["pk"], i["sk"]) for i in store.scan_prefix("RUN#")] == [("RUN#a", "META"), ("RUN#b", "META")]
    assert [(i["pk"], i["sk"]) for i in store.scan_prefix("CELL#")] == [("CELL#x", "HZ#1"), ("CELL#x", "HZ#2")]
    assert store.scan_prefix("REGION#") == []
    assert store.scan_prefix("RUN#a")[0]["status"] == "SUCCEEDED"


def test_types_survive(store):
    store.put({"pk": "T", "sk": "1", "i": 7, "neg": -3, "big": 1797530000123, "f": 0.30000000000000004,
               "b": True, "z": 0, "fz": 0.5, "s": "1.0", "l": [True, None, "x", 1, 2.25]})
    it = store.get("T", "1")
    assert it["i"] == 7 and type(it["i"]) is int
    assert it["big"] == 1797530000123 and type(it["big"]) is int
    assert it["f"] == 0.30000000000000004 and type(it["f"]) is float
    assert it["b"] is True and it["z"] == 0 and it["s"] == "1.0"
    assert it["l"] == [True, None, "x", 1, 2.25] and it["l"][0] is True
