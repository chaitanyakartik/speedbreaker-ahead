"""SIMULATED end to end through the real CLIs (STACK-LOCAL §10 E2E): synth .sba.zip -> import-drive -> process -> pack.

Two drives over the same SIMULATED route: after the first every hazard is Unconfirmed, after the second the breakers
are Confirmed with a table speed (SPEC §10.8, §11.7). Plumbing only; never an accuracy number."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(args, env):
    r = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def test_two_simulated_drives_confirm_breakers(tmp_path):
    env = {**os.environ, "SBA_DATA_DIR": str(tmp_path), "SBA_SQLITE_PATH": str(tmp_path / "sba.db"),
           "SBA_WORKFLOW_SYNC": "1"}
    pack_path = tmp_path / "public" / "packs" / "blr" / "latest.json"
    states = []
    for seed in (1, 2):
        z = tmp_path / f"d{seed}.sba.zip"
        _run(["tools/synth_drive.py", "--seed", str(seed), str(z)], env)
        out = _run(["tools/import_drive.py", str(z)], env)
        drive_id = out.split(":")[0].strip().splitlines()[-1]
        assert "SUCCEEDED" in _run(["-m", "sba.pipeline.cli", "process", drive_id], env)
        pack = json.loads(pack_path.read_text())
        assert pack["provenance"] == "SIMULATED"
        states.append({h["id"]: h for h in pack["hazards"]})
    assert states[0] and all(h["st"] == "unconfirmed" for h in states[0].values())
    assert set(states[1]) == set(states[0])  # the second drive merged into the same hazards
    breakers = [h for h in states[1].values() if h["t"] == "breaker"]
    assert breakers and all(h["st"] == "confirmed" and h["v"] in (25, 15, 10) for h in breakers)
    # Re-importing and re-processing the same drive changes nothing (SPEC §10.4).
    _run(["tools/import_drive.py", str(tmp_path / "d2.sba.zip")], env)
    _run(["-m", "sba.pipeline.cli", "rebuild"], env)
    rebuilt = {h["id"]: h for h in json.loads(pack_path.read_text())["hazards"]}
    # Within 1e-6 (the parity tolerance, STACK-LOCAL §12): the rebuild scores crossings against the final hazard
    # positions, so crossing times (and the decay between them) move by milliseconds.
    assert set(rebuilt) == set(states[1])
    for k, v in rebuilt.items():
        assert (v["n"], v["v"], v["sev"]) == (states[1][k]["n"], states[1][k]["v"], states[1][k]["sev"])
        assert abs(v["s"] - states[1][k]["s"]) < 1e-6
