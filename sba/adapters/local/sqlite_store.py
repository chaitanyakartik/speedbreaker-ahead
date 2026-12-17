"""HazardStore over SQLite: the one table `items(pk, sk, data)` (STACK-LOCAL §4.2), WAL mode.

Items are dicts with `pk` and `sk`; everything else is stored as JSON in `data`. `update` keeps an integer `version`
field and checks it when `expected_version` is given (optimistic concurrency, the DynamoDB condition-expression twin).
Thread-safe: one connection guarded by a lock (the API thread and the in-process workflow thread share it).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from sba.ports import ConflictError


class SqliteStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("CREATE TABLE IF NOT EXISTS items (pk TEXT NOT NULL, sk TEXT NOT NULL, data JSON NOT NULL, "
                         "PRIMARY KEY (pk, sk))")

    @staticmethod
    def _row(pk: str, sk: str, data: str) -> dict:
        return {"pk": pk, "sk": sk, **json.loads(data)}

    @staticmethod
    def _data(item: dict) -> str:
        return json.dumps({k: v for k, v in item.items() if k not in ("pk", "sk")}, sort_keys=True,
                          allow_nan=False)

    def get(self, pk: str, sk: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT pk, sk, data FROM items WHERE pk=? AND sk=?", (pk, sk)).fetchone()
        return self._row(*r) if r else None

    def query(self, pk: str, sk_prefix: str = "") -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT pk, sk, data FROM items WHERE pk=? AND substr(sk, 1, ?)=? ORDER BY sk",
                (pk, len(sk_prefix), sk_prefix)).fetchall()
        return [self._row(*r) for r in rows]

    def scan_prefix(self, pk_prefix: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT pk, sk, data FROM items WHERE substr(pk, 1, ?)=? ORDER BY pk, sk",
                (len(pk_prefix), pk_prefix)).fetchall()
        return [self._row(*r) for r in rows]

    def put(self, item: dict, if_absent: bool = False) -> bool:
        """Write the item. With if_absent, returns False (and writes nothing) when it already exists."""
        pk, sk = item["pk"], item["sk"]
        with self._lock:
            if if_absent:
                cur = self._db.execute("INSERT OR IGNORE INTO items (pk, sk, data) VALUES (?, ?, ?)",
                                       (pk, sk, self._data(item)))
                return cur.rowcount == 1
            self._db.execute("INSERT OR REPLACE INTO items (pk, sk, data) VALUES (?, ?, ?)",
                             (pk, sk, self._data(item)))
            return True

    def update(self, pk: str, sk: str, set_: dict, expected_version: int | None = None) -> dict:
        """Merge `set_` into the item (creating it if absent), bump `version`. Raises ConflictError on a version
        mismatch (a missing item has version 0)."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                r = self._db.execute("SELECT data FROM items WHERE pk=? AND sk=?", (pk, sk)).fetchone()
                cur = json.loads(r[0]) if r else {}
                v = int(cur.get("version") or 0)
                if expected_version is not None and int(expected_version) != v:
                    raise ConflictError(f"{pk}/{sk}: expected version {expected_version}, found {v}")
                cur.update({k: val for k, val in set_.items() if k not in ("pk", "sk")})
                cur["version"] = v + 1
                self._db.execute("INSERT OR REPLACE INTO items (pk, sk, data) VALUES (?, ?, ?)",
                                 (pk, sk, self._data(cur)))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return {"pk": pk, "sk": sk, **cur}

    def delete(self, pk: str, sk: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM items WHERE pk=? AND sk=?", (pk, sk))

    def close(self) -> None:
        with self._lock:
            self._db.close()
