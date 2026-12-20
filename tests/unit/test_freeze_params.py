import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import freeze_params as fp  # noqa: E402

from sba.config import PARAMS_DIR, load_params  # noqa: E402


def test_freeze_default_hash_matches_load_params(tmp_path, capsys):
    out = tmp_path / "frozen.json"
    assert fp.main([str(PARAMS_DIR / "default.json"), "--out", str(out), "--version", "p2-frozen"]) == 0
    p = load_params(out)
    assert p["params_version"] == "p2-frozen"
    printed = capsys.readouterr().out
    assert p["params_hash"] in printed
    assert "params FROZEN" in printed and "SBA_PARAMS=sba/params/frozen.json" in printed
    # everything but params_version is copied unchanged
    src = json.loads((PARAMS_DIR / "default.json").read_text())
    got = json.loads(out.read_text())
    src.pop("params_version")
    got.pop("params_version")
    assert src == got


def test_refuses_overwrite_without_force(tmp_path, capsys):
    out = tmp_path / "frozen.json"
    assert fp.main([str(PARAMS_DIR / "default.json"), "--out", str(out)]) == 0
    first = out.read_bytes()
    assert json.loads(first)["params_version"] == "p1-default-frozen"
    tuned = tmp_path / "tuned.json"
    d = json.loads(first)
    d["params_version"] = "p1-tuned"
    tuned.write_text(json.dumps(d))
    assert fp.main([str(tuned), "--out", str(out)]) == 1
    assert "--force" in capsys.readouterr().err
    assert out.read_bytes() == first
    assert fp.main([str(tuned), "--out", str(out), "--force", "--version", "p3"]) == 0
    assert load_params(out)["params_version"] == "p3"


def test_learnings_line_format(tmp_path):
    r = fp.freeze(PARAMS_DIR / "default.json", tmp_path / "f.json", "p2")
    line = fp.learnings_line(r, now=datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc), sha="abc1234")
    assert line.startswith("- 2026-12-18 14:30 IST: params FROZEN:")
    assert r["params_hash"] in line and "git abc1234" in line and "`p2`" in line
