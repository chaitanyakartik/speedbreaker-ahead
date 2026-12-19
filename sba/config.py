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


STORAGE_KINDS = ("local", "s3")
STORE_KINDS = ("sqlite", "dynamodb")
WORKFLOW_KINDS = ("inproc", "stepfunctions", "deferred")


def check_combination(storage_kind: str, store_kind: str, wf_kind: str) -> None:
    """Refuse unknown adapter names. Inside Lambda (AWS_LAMBDA_FUNCTION_NAME set) refuse anything but
    s3 + dynamodb + stepfunctions|deferred: a Lambda has no lasting disk or process (STACK-LOCAL §8). On the laptop
    any mix works, but an AWS adapter needs exactly AWS_PROFILE=winterhacks AWS_REGION=ap-south-1."""
    for name, val, ok in (("SBA_STORAGE", storage_kind, STORAGE_KINDS), ("SBA_STORE", store_kind, STORE_KINDS),
                          ("SBA_WORKFLOW", wf_kind, WORKFLOW_KINDS)):
        if val not in ok:
            raise ValueError(f"{name}={val!r}: must be one of {', '.join(ok)}")
    if env("AWS_LAMBDA_FUNCTION_NAME"):
        if storage_kind != "s3" or store_kind != "dynamodb" or wf_kind not in ("stepfunctions", "deferred"):
            raise RuntimeError(
                f"inside Lambda only SBA_STORAGE=s3, SBA_STORE=dynamodb, SBA_WORKFLOW=stepfunctions|deferred are "
                f"valid (got {storage_kind}, {store_kind}, {wf_kind}); STACK-LOCAL §8")
    elif storage_kind == "s3" or store_kind == "dynamodb" or wf_kind == "stepfunctions":
        # On the laptop an AWS adapter runs with the owner's credentials: only ever the one profile (CLAUDE.md).
        if env("AWS_PROFILE") != "winterhacks" or env("AWS_REGION") != "ap-south-1":
            raise RuntimeError("an AWS adapter on the laptop needs AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 "
                               "(CLAUDE.md); got AWS_PROFILE=" + (env("AWS_PROFILE") or "<unset>"))


def make_storage(kind: str):
    if kind == "s3":
        from sba.adapters.aws.s3_storage import S3Storage

        return S3Storage(env("SBA_BUCKET_RAW"), env("SBA_BUCKET_PUBLIC"), region=env("AWS_REGION") or None,
                         public_base=env("SBA_PUBLIC_BASE"))
    from sba.adapters.local.fs_storage import FsStorage

    return FsStorage(data_dir(), api_base=env("SBA_API_BASE", "/v1"))


def make_store(kind: str):
    if kind == "dynamodb":
        from sba.adapters.aws.dynamo_store import DynamoStore

        return DynamoStore(env("SBA_TABLE"), region=env("AWS_REGION") or None)
    from sba.adapters.local.sqlite_store import SqliteStore

    sqlite_path = Path(env("SBA_SQLITE_PATH", str(data_dir() / "sba.db")))
    if not sqlite_path.is_absolute():
        sqlite_path = REPO_ROOT / sqlite_path
    return SqliteStore(sqlite_path)


def make_workflow(kind: str, ports):
    if kind == "stepfunctions":
        from sba.adapters.aws.sfn_workflow import SfnWorkflow

        return SfnWorkflow(ports, env("SBA_PIPELINE_ARN"), region=env("AWS_REGION") or None)
    from sba.adapters.local.inproc_workflow import InprocWorkflow

    return InprocWorkflow(ports, mode=kind, sync=env("SBA_WORKFLOW_SYNC", "0") == "1")


ROUTES_KINDS = ("local", "aws")


def make_routes(kind: str, storage=None):
    """Navigate's RouteProvider (CONTRACTS §15): SBA_ROUTES=aws -> Amazon Location Routes v2 (the api Lambda sets it);
    unset/local -> the SIMULATED local provider (recorded drive tracks + synthetic arcs), no network."""
    if kind not in ROUTES_KINDS:
        raise ValueError(f"SBA_ROUTES={kind!r}: must be one of {', '.join(ROUTES_KINDS)}")
    if kind == "aws":
        if not env("AWS_LAMBDA_FUNCTION_NAME") and (env("AWS_PROFILE") != "winterhacks"
                                                     or env("AWS_REGION") != "ap-south-1"):
            raise RuntimeError("SBA_ROUTES=aws on the laptop needs AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 "
                               "(CLAUDE.md)")
        from sba.adapters.aws.location_routes import LocationRoutes

        return LocationRoutes(region=env("AWS_REGION") or None)
    from sba.adapters.local.fake_routes import LocalRoutes

    return LocalRoutes(storage)


def make_ports():
    """Adapter factory: each port picked by its own env var; default all-local (STACK-LOCAL §5, §8).
    SBA_STORAGE=local|s3, SBA_STORE=sqlite|dynamodb, SBA_WORKFLOW=inproc|stepfunctions|deferred. Any mix works on the
    laptop; inside Lambda only the AWS combination does (`check_combination`)."""
    storage_kind = env("SBA_STORAGE", "local")
    store_kind = env("SBA_STORE", "sqlite")
    wf_kind = env("SBA_WORKFLOW", "inproc")
    check_combination(storage_kind, store_kind, wf_kind)
    ports = Ports(storage=make_storage(storage_kind), store=make_store(store_kind), workflow=None,
                  params=load_params())
    ports.workflow = make_workflow(wf_kind, ports)
    # ports.routes stays None: POST /v1/route builds it on first use, so a routes misconfiguration never takes down
    # the other routes (health, login, drives).
    return ports


_PASSCODE_CACHE: dict[str, str] = {}


def write_passcode() -> str:
    """The write passcode routes compare `x-sba-passcode` with. On AWS (`SBA_PASSCODE_PARAM` set, e.g.
    `/sba/write-passcode`) it is the SSM SecureString, read once per process (once per Lambda cold start); otherwise
    `SBA_WRITE_PASSCODE` from the environment / .env. Empty means writes are disabled."""
    param = env("SBA_PASSCODE_PARAM")
    if not param:
        return env("SBA_WRITE_PASSCODE")
    if param not in _PASSCODE_CACHE:
        import boto3

        ssm = boto3.client("ssm", region_name=env("AWS_REGION") or None)
        _PASSCODE_CACHE[param] = ssm.get_parameter(Name=param, WithDecryption=True)["Parameter"]["Value"]
    return _PASSCODE_CACHE[param]


def reset_passcode_cache() -> None:
    _PASSCODE_CACHE.clear()


class Ports:
    def __init__(self, storage, store, workflow, params, routes=None):
        self.storage = storage
        self.store = store
        self.workflow = workflow
        self.params = params
        self.routes = routes  # Navigate's RouteProvider (make_routes); None -> built on first use by POST /v1/route
