"""StorageAdapter over the local disk (STACK-LOCAL §4.1).

`raw/...` and `derived/...` keys live under `$SBA_DATA_DIR/raw-store/<key>` (private); `pub/...` keys live under
`$SBA_DATA_DIR/public/<key without pub/>` (served as static files at `/<key without pub/>`).
`presign_put` returns `{api_base}/_blob/<key>`: the local API's PUT route, which checks only `x-sba-passcode`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_KEY_RE = re.compile(r"^(raw|derived|pub)/[A-Za-z0-9._\-/]+$")


class FsStorage:
    def __init__(self, data_dir: str | Path, api_base: str = "/v1"):
        self.root = Path(data_dir)
        self.api_base = api_base.rstrip("/")

    @staticmethod
    def check_key(key: str) -> str:
        if not isinstance(key, str) or not _KEY_RE.match(key) or ".." in key.split("/") or "//" in key \
                or key.endswith("/"):
            raise ValueError(f"bad storage key: {key!r}")
        return key

    def path_for(self, key: str) -> Path:
        self.check_key(key)
        if key.startswith("pub/"):
            return self.root / "public" / key[4:]
        return self.root / "raw-store" / key

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        p = self.path_for(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".tmp{os.getpid()}")
        tmp.write_bytes(data)
        os.replace(tmp, p)  # atomic: a reader never sees half a file

    def get_bytes(self, key: str) -> bytes:
        p = self.path_for(key)
        if not p.is_file():
            raise KeyError(key)
        return p.read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self.path_for(key).is_file()
        except ValueError:
            return False

    def list(self, prefix: str) -> list[str]:
        """Every key starting with `prefix` (a key prefix, not necessarily a directory), sorted."""
        if prefix.startswith("pub/"):
            base, strip = self.root / "public", "pub/"
        elif prefix.startswith(("raw/", "derived/")):
            base, strip = self.root / "raw-store", ""
        else:
            raise ValueError(f"bad storage prefix: {prefix!r}")
        rest = prefix[len(strip):]
        start = base / rest.rsplit("/", 1)[0] if "/" in rest else base
        if not start.exists():
            return []
        out = []
        for f in start.rglob("*"):
            if f.is_file() and ".tmp" not in f.name:
                k = strip + f.relative_to(base).as_posix()
                if k.startswith(prefix):
                    out.append(k)
        return sorted(out)

    def presign_put(self, key: str, content_type: str, expires_s: int = 900) -> dict:
        self.check_key(key)
        return {"url": f"{self.api_base}/_blob/{key}", "headers": {"Content-Type": content_type},
                "expires_in": expires_s}

    def public_url(self, key: str) -> str:
        self.check_key(key)
        if not key.startswith("pub/"):
            raise ValueError(f"not a public key: {key}")
        return "/" + key[4:]
