import threading

import pytest

from sba.adapters.local.sqlite_store import SqliteStore
from sba.ports import ConflictError


@pytest.fixture
def store(tmp_path):
    s = SqliteStore(tmp_path / "sba.db")
    yield s
    s.close()


def test_put_get_query_scan_delete(store):
    assert store.put({"pk": "CELL#abc", "sk": "HZ#2", "x": 1.5})
    assert store.put({"pk": "CELL#abc", "sk": "HZ#1", "x": [1, None]})
    store.put({"pk": "CELL#abd", "sk": "HZ#3"})
    store.put({"pk": "DRIVE#1", "sk": "META", "status": "uploaded"})
    assert store.get("CELL#abc", "HZ#1") == {"pk": "CELL#abc", "sk": "HZ#1", "x": [1, None]}
    assert store.get("CELL#abc", "nope") is None
    assert [i["sk"] for i in store.query("CELL#abc")] == ["HZ#1", "HZ#2"]
    assert [i["sk"] for i in store.query("CELL#abc", "HZ#2")] == ["HZ#2"]
    assert [i["pk"] for i in store.scan_prefix("CELL#")] == ["CELL#abc", "CELL#abc", "CELL#abd"]
    assert store.scan_prefix("CELL%") == [] and store.query("CELL#abc", "HZ_") == []  # no LIKE wildcards
    store.delete("CELL#abc", "HZ#1")
    assert store.get("CELL#abc", "HZ#1") is None


def test_if_absent(store):
    assert store.put({"pk": "a", "sk": "b", "v": 1}, if_absent=True)
    assert not store.put({"pk": "a", "sk": "b", "v": 2}, if_absent=True)
    assert store.get("a", "b")["v"] == 1


def test_update_versions(store):
    it = store.update("a", "b", {"x": 1})
    assert it["version"] == 1 and it["x"] == 1
    it = store.update("a", "b", {"y": 2}, expected_version=1)
    assert it == {"pk": "a", "sk": "b", "x": 1, "y": 2, "version": 2}
    with pytest.raises(ConflictError):
        store.update("a", "b", {"x": 9}, expected_version=1)
    assert store.get("a", "b")["x"] == 1
    with pytest.raises(ConflictError):
        store.update("new", "item", {"x": 1}, expected_version=3)


def test_persists_and_threads(tmp_path):
    s = SqliteStore(tmp_path / "x.db")
    errs = []

    def w(i):
        try:
            for j in range(20):
                s.put({"pk": f"P#{i}", "sk": f"S#{j:02d}", "i": i})
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    s.close()
    s2 = SqliteStore(tmp_path / "x.db")
    assert len(s2.scan_prefix("P#")) == 80
    s2.close()
