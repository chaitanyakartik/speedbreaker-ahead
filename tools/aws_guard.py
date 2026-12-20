"""Shared by the owner-run AWS tools (AWS-MIGRATION §6): the profile guard, `.env.aws`, and AWS ports.

CLAUDE.md: every AWS command uses exactly AWS_PROFILE=winterhacks AWS_REGION=ap-south-1. Each tool calls
`require_profile()` before any AWS call and exits 2 otherwise. `.env.aws` (gitignored, written by
`tools/outputs_to_env.py`) holds the bucket, table and ARN names; its values override the environment, because `.env`
(loaded by sba.config at import) holds the local values of the same names.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

PROFILE = "winterhacks"
REGION = "ap-south-1"
ENV_AWS = REPO_ROOT / ".env.aws"


class Refused(SystemExit):
    pass


def require_profile(tool: str) -> None:
    """Exit 2 unless exactly AWS_PROFILE=winterhacks and AWS_REGION=ap-south-1 are set."""
    prof, reg = os.environ.get("AWS_PROFILE", ""), os.environ.get("AWS_REGION", "")
    if prof != PROFILE or reg != REGION:
        print(f"refusing: {tool} needs AWS_PROFILE={PROFILE} AWS_REGION={REGION} "
              f"(got AWS_PROFILE={prof or '<unset>'} AWS_REGION={reg or '<unset>'}); see CLAUDE.md", file=sys.stderr)
        raise Refused(2)


def load_env_aws(path: Path | None = None) -> dict:
    """KEY=VALUE lines of .env.aws into os.environ (overriding). Returns what was read."""
    p = Path(path) if path else ENV_AWS
    out = {}
    if not p.exists():
        return out
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #", 1)[0].strip().strip('"').strip("'")
        out[k.strip()] = v
        os.environ[k.strip()] = v
    return out


def need(*names: str) -> dict:
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"missing {', '.join(missing)}: run `python tools/outputs_to_env.py > .env.aws` after the deploy",
              file=sys.stderr)
        raise Refused(2)
    return {n: os.environ[n] for n in names}


def aws_ports(workflow: str = "deferred"):
    """S3 + DynamoDB ports from .env.aws names. The workflow is never started by these tools."""
    from sba.adapters.aws.dynamo_store import DynamoStore
    from sba.adapters.aws.s3_storage import S3Storage
    from sba.adapters.local.inproc_workflow import InprocWorkflow
    from sba.config import Ports, load_params

    e = need("SBA_BUCKET_RAW", "SBA_BUCKET_PUBLIC", "SBA_TABLE")
    ports = Ports(storage=S3Storage(e["SBA_BUCKET_RAW"], e["SBA_BUCKET_PUBLIC"], region=REGION,
                                    public_base=os.environ.get("SBA_PUBLIC_BASE", "")),
                  store=DynamoStore(e["SBA_TABLE"], region=REGION), workflow=None, params=load_params())
    ports.workflow = InprocWorkflow(ports, mode=workflow)
    return ports


def local_ports(data_dir: str | Path | None = None, sqlite_path: str | Path | None = None, sync: bool = True):
    from sba.adapters.local.fs_storage import FsStorage
    from sba.adapters.local.inproc_workflow import InprocWorkflow
    from sba.adapters.local.sqlite_store import SqliteStore
    from sba.config import Ports, data_dir as default_dir, load_params

    d = Path(data_dir) if data_dir else default_dir()
    db = Path(sqlite_path) if sqlite_path else d / "sba.db"
    ports = Ports(storage=FsStorage(d), store=SqliteStore(db), workflow=None, params=load_params())
    ports.workflow = InprocWorkflow(ports, sync=sync)
    return ports


def boto3_session():
    import boto3

    return boto3.Session(profile_name=PROFILE, region_name=REGION)
