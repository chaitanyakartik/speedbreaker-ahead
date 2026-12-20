"""Third overnight review: `make rebuild` must use the CURRENT params (re-detect drives whose saved detections were
made with other params) and must refuse, not publish an empty pack, when drives were only imported. SIMULATED."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(args, env, ok=True):
    r = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    if ok:
        assert r.returncode == 0, r.stdout + r.stderr
    return r


def test_rebuild_redetects_and_refuses_imported_only(tmp_path):
    env = {**os.environ, "SBA_DATA_DIR": str(tmp_path), "SBA_SQLITE_PATH": str(tmp_path / "sba.db"),
           "SBA_WORKFLOW_SYNC": "1", "SBA_PARAMS": str(ROOT / "sba" / "params" / "default.json")}
    z = tmp_path / "d.sba.zip"
    _run(["tools/synth_drive.py", "--seed", "1", str(z)], env)
    did = _run(["tools/import_drive.py", str(z)], env).stdout.split(":")[0].strip().splitlines()[-1]

    # Imported but never processed: rebuild refuses and writes no pack.
    r = _run(["-m", "sba.pipeline.cli", "rebuild"], env, ok=False)
    assert r.returncode == 1 and "make process" in r.stderr
    pack = tmp_path / "public" / "packs" / "blr" / "latest.json"
    assert not pack.exists()

    _run(["-m", "sba.pipeline.cli", "process", did], env)
    assert json.loads(pack.read_text())["hazards"]

    # New params (an impossible threshold): the rebuild must re-detect, so the hazards disappear.
    p = json.loads((ROOT / "sba" / "params" / "default.json").read_text())
    p["events"]["k_sigma"] = 50.0
    p["events"]["T_min_mps2"] = 50.0
    tuned = tmp_path / "tuned.json"
    tuned.write_text(json.dumps(p))
    out = _run(["-m", "sba.pipeline.cli", "rebuild"], {**env, "SBA_PARAMS": str(tuned)}).stdout
    assert "re-detected" in out
    assert json.loads(pack.read_text())["hazards"] == []
