"""The dev/test split file `data/split.json` (docs/CONTRACTS.md §13, SPEC §13.1). Pure loader: it never writes.

    {"dev": ["<drive_id>", ...], "test": ["<drive_id>", ...], "written_at": "<ISO time>", "note": "..."}

The owner writes it by hand (no tool writes it). The dated LEARNINGS line written before the first lap stays the
record of the split; this file is its machine-readable copy for `make tune`.
"""
from __future__ import annotations

import json
from pathlib import Path

from sba.config import REPO_ROOT

DEFAULT_PATH = REPO_ROOT / "data" / "split.json"


class SplitError(ValueError):
    """The split file is missing or malformed, or a drive is not allowed by it."""


def load_split(path: str | Path = DEFAULT_PATH) -> dict:
    """Read and validate the split. Raises SplitError with a message for the owner."""
    p = Path(path)
    if not p.is_file():
        raise SplitError(f"{p} not found: write it by hand from the LEARNINGS split line "
                         "(template: data/split.example.json; docs/CONTRACTS.md §13)")
    try:
        s = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise SplitError(f"{p}: not valid JSON ({e})") from None
    if not isinstance(s, dict):
        raise SplitError(f"{p}: must be a JSON object")
    for k in ("dev", "test"):
        v = s.get(k)
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
            raise SplitError(f"{p}: `{k}` must be a list of drive_id strings")
        if len(set(v)) != len(v):
            raise SplitError(f"{p}: `{k}` lists a drive twice")
        for x in v:
            if "/" in x or "\\" in x or x in (".", ".."):
                raise SplitError(f"{p}: {x!r} is not a drive_id")
    both = sorted(set(s["dev"]) & set(s["test"]))
    if both:
        raise SplitError(f"{p}: in both dev and test: {', '.join(both)}")
    return {"dev": list(s["dev"]), "test": list(s["test"]), "written_at": s.get("written_at"),
            "note": s.get("note"), "path": str(p)}


def check_dev(split: dict, drive_ids: list[str]) -> list[str]:
    """The drives a dev-only tool may open: each must be in `dev`. Raises SplitError otherwise."""
    for d in drive_ids:
        if d in split["test"]:
            raise SplitError(f"refused {d}: it is a TEST drive (SPEC §13.1: test laps stay unopened until the freeze)")
        if d not in split["dev"]:
            raise SplitError(f"refused {d}: not in the split's dev list")
    return list(drive_ids)
