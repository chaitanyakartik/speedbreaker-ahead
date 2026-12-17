"""`make freeze-params` (SPEC §13.1): write `sba/params/frozen.json` and print its hash for docs/LEARNINGS.md.

    python tools/freeze_params.py [SOURCE.json] [--version p2-frozen] [--out sba/params/frozen.json] [--force]

- SOURCE defaults to the params in use (`SBA_PARAMS`, else `sba/params/default.json`): a tuned file can be passed.
- `params_version` is set to `--version` (default: the source's version with `-frozen` appended, unless it already ends
  so). Everything else is copied unchanged.
- Refuses to overwrite an existing frozen file unless `--force` (a change after the freeze moves the drive that
  justified it into "dev", SPEC §13.1).
- The hash printed is exactly `sba.config.load_params(out)["params_hash"]`: `sha256:` + the first 16 hex digits of the
  sha256 of the bytes written.
- It never writes docs/LEARNINGS.md: it prints the line to paste there.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sba.config import PARAMS_DIR, git_sha, params_path  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


def params_hash(data: bytes) -> str:
    """The same hash sba.config.load_params computes."""
    return "sha256:" + hashlib.sha256(data).hexdigest()[:16]


def freeze(source: Path, out: Path, version: str | None = None, force: bool = False) -> dict:
    src_bytes = Path(source).read_bytes()
    params = json.loads(src_bytes)
    if not isinstance(params, dict):
        raise ValueError(f"{source}: params must be a JSON object")
    old = str(params.get("params_version") or "p1")
    new = version or (old if old.endswith("-frozen") else old + "-frozen")
    if out.exists() and not force:
        raise FileExistsError(f"{out} exists (hash {params_hash(out.read_bytes())}); a re-freeze needs --force "
                              "and a LEARNINGS line saying which drive moves into dev (SPEC §13.1)")
    params["params_version"] = new
    data = (json.dumps(params, indent=2, ensure_ascii=False) + "\n").encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, out)
    return {"out": str(out), "source": str(source), "params_version": new, "params_hash": params_hash(data),
            "source_hash": params_hash(src_bytes)}


def learnings_line(r: dict, now: datetime | None = None, sha: str | None = None) -> str:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    try:
        out = Path(r["out"]).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        out = r["out"]
    try:
        src = Path(r["source"]).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        src = Path(r["source"]).name
    return (f"- {now:%Y-%m-%d} {now:%H:%M} IST: params FROZEN: `{out}` params_version `{r['params_version']}` "
            f"params_hash `{r['params_hash']}` (from `{src}`, {r['source_hash']}), git {sha or git_sha()}. "
            "Dev = D1 only; the test laps are opened only after this line.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/freeze_params.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("source", nargs="?", default=None, help="params file to freeze (default: the params in use)")
    ap.add_argument("--version", default=None, help="params_version to set, e.g. p2-frozen")
    ap.add_argument("--out", default=str(PARAMS_DIR / "frozen.json"))
    ap.add_argument("--force", action="store_true", help="overwrite an existing frozen file")
    a = ap.parse_args(argv)
    source = Path(a.source) if a.source else params_path()
    out = Path(a.out)
    if source.resolve() == out.resolve():
        print(f"refused: source and output are the same file ({out}); pass the tuned file or default.json",
              file=sys.stderr)
        return 2
    try:
        r = freeze(source, out, a.version, a.force)
    except (FileExistsError, FileNotFoundError, ValueError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    print(f"wrote {r['out']}")
    print(f"params_version {r['params_version']}")
    print(f"params_hash    {r['params_hash']}")
    print("")
    print("Paste this line into docs/LEARNINGS.md (this tool never writes it):")
    print(learnings_line(r))
    print("")
    print("Then set SBA_PARAMS=sba/params/frozen.json in .env (without it every tool keeps using default.json),")
    print("restart the API, and check that `make prove` prints this params_hash.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
