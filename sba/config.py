"""Environment parsing, params loading and the adapter factory (STACK-LOCAL §5, §8)."""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PARAMS_DIR = Path(__file__).resolve().parent / "params"


def load_dotenv(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from the repo's .env into os.environ (existing env wins). Strips ` # comments`."""
    p = path or REPO_ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #", 1)[0].split("\t#", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(k.strip(), v)


load_dotenv()


def env(name: str, default: str = "") -> str:
    v = os.environ.get(name, "")
    return v if v != "" else default


def data_dir() -> Path:
    d = Path(env("SBA_DATA_DIR", str(REPO_ROOT / ".sba-data")))
    if not d.is_absolute():
        d = REPO_ROOT / d
    return d


def params_path() -> Path:
    p = Path(env("SBA_PARAMS", str(PARAMS_DIR / "default.json")))
    if not p.is_absolute():
        p = REPO_ROOT / p
    if not p.exists():  # frozen.json does not exist until `make freeze-params`
        p = PARAMS_DIR / "default.json"
    return p


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    return json.loads(raw), "sha256:" + hashlib.sha256(raw).hexdigest()[:16]


def load_params(path: str | Path | None = None) -> dict:
    """The params dict, with `params_hash` added. Pure code receives this dict as an argument."""
    p, h = _load(str(path or params_path()))
    out = json.loads(json.dumps(p))
    out["params_hash"] = h
    return out


def git_sha() -> str:
    try:
        head = (REPO_ROOT / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref:"):
            ref = REPO_ROOT / ".git" / head.split(" ", 1)[1]
            if ref.exists():
                return ref.read_text().strip()[:7]
            packed = REPO_ROOT / ".git" / "packed-refs"
            for line in packed.read_text().splitlines() if packed.exists() else []:
                if line.endswith(head.split(" ", 1)[1]):
                    return line[:7]
            return "unknown"
        return head[:7]
    except OSError:
        return "unknown"


def make_ports():
    """Adapter factory: each port picked by its own env var; default all-local (STACK-LOCAL §5)."""
    from sba.adapters.local.fs_storage import FsStorage
    from sba.adapters.local.sqlite_store import SqliteStore

    storage_kind = env("SBA_STORAGE", "local")
    store_kind = env("SBA_STORE", "sqlite")
    wf_kind = env("SBA_WORKFLOW", "inproc")
    if storage_kind != "local" or store_kind != "sqlite":
        raise NotImplementedError("AWS adapters are not built yet (W5); use SBA_STORAGE=local SBA_STORE=sqlite")
    storage = FsStorage(data_dir(), api_base=env("SBA_API_BASE", "/v1"))
    sqlite_path = Path(env("SBA_SQLITE_PATH", str(data_dir() / "sba.db")))
    if not sqlite_path.is_absolute():
        sqlite_path = REPO_ROOT / sqlite_path
    store = SqliteStore(sqlite_path)
    from sba.adapters.local.inproc_workflow import InprocWorkflow

    ports = Ports(storage=storage, store=store, workflow=None, params=load_params())
    ports.workflow = InprocWorkflow(ports, mode=wf_kind, sync=env("SBA_WORKFLOW_SYNC", "0") == "1")
    return ports


class Ports:
    def __init__(self, storage, store, workflow, params):
        self.storage = storage
        self.store = store
        self.workflow = workflow
        self.params = params
