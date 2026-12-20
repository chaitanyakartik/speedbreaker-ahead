import pytest

from sba.adapters.local.fs_storage import FsStorage


def test_namespaces_round_trip_and_list(tmp_path):
    st = FsStorage(tmp_path, api_base="/v1")
    st.put_bytes("raw/D1/chunk-00000.json.gz", b"abc", "application/gzip")
    st.put_bytes("raw/D1/drive.json", b"{}", "application/json")
    st.put_bytes("derived/D1/track.json", b"{}", "application/json")
    st.put_bytes("pub/packs/blr/latest.json", b"{}", "application/json")
    assert (tmp_path / "raw-store/raw/D1/chunk-00000.json.gz").read_bytes() == b"abc"
    assert (tmp_path / "public/packs/blr/latest.json").exists()
    assert st.get_bytes("raw/D1/chunk-00000.json.gz") == b"abc"
    assert st.exists("raw/D1/drive.json") and not st.exists("raw/D2/drive.json")
    assert st.list("raw/D1/") == ["raw/D1/chunk-00000.json.gz", "raw/D1/drive.json"]
    assert st.list("raw/D1/chunk-") == ["raw/D1/chunk-00000.json.gz"]
    assert st.list("raw/") == ["raw/D1/chunk-00000.json.gz", "raw/D1/drive.json"]
    assert st.list("pub/packs/") == ["pub/packs/blr/latest.json"]
    assert st.list("derived/D9/") == []
    with pytest.raises(KeyError):
        st.get_bytes("raw/D1/missing")


def test_urls(tmp_path):
    st = FsStorage(tmp_path, api_base="/v1")
    ps = st.presign_put("raw/D1/chunk-00003.json.gz", "application/gzip")
    assert ps == {"url": "/v1/_blob/raw/D1/chunk-00003.json.gz", "headers": {"Content-Type": "application/gzip"},
                  "expires_in": 900}
    assert st.public_url("pub/voice/en-IN/a_100_15.mp3") == "/voice/en-IN/a_100_15.mp3"


@pytest.mark.parametrize("key", ["../x", "raw/../../etc/passwd", "/abs/raw", "other/x", "raw/a//b", "raw/D1/"])
def test_bad_keys_refused(tmp_path, key):
    st = FsStorage(tmp_path)
    with pytest.raises(ValueError):
        st.put_bytes(key, b"x", "text/plain")
