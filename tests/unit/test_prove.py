"""make prove / make prove-sim: refusal path, no-write path, real path (on a relabelled copy in tmp), SIMULATED labels."""
import csv
import gzip
import json

import pytest

from sba.eval import prove, prove_sim
from sba.sim.synth_drive import make_drive


def _write_drive(root, drive, chunks, truth=None):
    d = root / drive["drive_id"]
    d.mkdir(parents=True)
    (d / "drive.json").write_text(json.dumps(drive))
    for ch in chunks:
        with gzip.open(d / f"chunk-{ch['seq']:05d}.json.gz", "wt") as fh:
            json.dump(ch, fh)
    if truth is not None:
        with open(d / "labels.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["drive_id", "pass_dir", "t_video_s", "t_ms", "catalog_id", "class", "rating", "labeller", "note"])
            for t in truth:
                w.writerow([drive["drive_id"], "fwd", "", t["t_ms"], "", t["class"], "", "test", ""])
    return d


SPEC = {"route": [["straight", 300.0]], "speed_kmh": 25, "humps": [{"at_m": 150.0}, {"at_m": 250.0}],
        "others": [{"at_m": 200.0}]}


def test_refuses_simulated_and_writes_nothing(tmp_path, capsys):
    drives = tmp_path / "drives"
    drives.mkdir()
    (drives / ".gitkeep").write_text("")
    drive, chunks, truth = make_drive(SPEC, 1)
    _write_drive(drives, drive, chunks, truth)
    out, exp = tmp_path / "results" / "prove", tmp_path / "expected.json"
    rc = prove.main(["--drives-dir", str(drives), "--out", str(out), "--expected", str(exp)])
    lines = capsys.readouterr().out.strip().splitlines()
    assert rc == 0
    assert lines[-1] == "no labelled real test drives yet"
    assert any("refused" in ln and "simulated" in ln for ln in lines)
    assert not out.exists() and not exp.exists() and not (tmp_path / "results").exists()


def test_empty_dir_prints_the_exact_line(tmp_path, capsys):
    rc = prove.main(["--drives-dir", str(tmp_path / "nope"), "--out", str(tmp_path / "o"),
                     "--expected", str(tmp_path / "e.json")])
    assert rc == 0 and capsys.readouterr().out == "no labelled real test drives yet\n"
    assert not (tmp_path / "o").exists()


def test_real_path_metrics_and_gate(tmp_path, capsys):
    # A synthetic drive RELABELLED as real only inside this temp dir, to exercise the real code path. Never committed.
    drive, chunks, truth = make_drive(SPEC, 2)
    drive = dict(drive, provenance="real", simulated=False, source="pwa")
    drives = tmp_path / "drives"
    _write_drive(drives, drive, chunks, truth)
    out, exp = tmp_path / "out", tmp_path / "expected.json"
    rc = prove.main(["--drives-dir", str(drives), "--out", str(out), "--expected", str(exp)])
    assert rc == 0
    m = json.loads((out / "metrics.json").read_text())
    assert m["n_drives"] == 1 and m["headline"]["n_breaker_labels"] == 2
    assert m["tol"]["1.0"]["recall"]["wilson95"][0] is not None
    assert (out / "report.md").exists() and not exp.exists()
    exp.write_text(json.dumps(m["headline"]))
    assert prove.main(["--drives-dir", str(drives), "--out", str(out), "--expected", str(exp)]) == 0
    bad = dict(m["headline"], tp=m["headline"]["tp"] + 1)
    exp.write_text(json.dumps(bad))
    assert prove.main(["--drives-dir", str(drives), "--out", str(out), "--expected", str(exp)]) == 1
    capsys.readouterr()
    assert prove.main(["--drives-dir", str(drives), "--out", str(out), "--expected", str(exp),
                       "--drive", drive["drive_id"]]) == 0
    assert "breaker recall" in capsys.readouterr().out


@pytest.fixture(scope="module")
def sim_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("prove-sim")
    lines = []
    m = prove_sim.run(out, echo=lines.append)
    return out, lines, m


def test_prove_sim_labels_everything_simulated(sim_run):
    out, lines, m = sim_run
    assert lines and all("SIMULATED" in ln and m["params_hash"] in ln and m["git_sha"] in ln for ln in lines)
    assert all("SIMULATED" in ln for ln in (out / "report.md").read_text().splitlines() if ln.strip())
    assert m["provenance"] == "SIMULATED" and m["headline"].startswith("SIMULATED")
    assert all(d["provenance"] == "SIMULATED" for d in m["per_drive"])


def test_prove_sim_is_deterministic(sim_run, tmp_path):
    out, _, _ = sim_run
    prove_sim.run(tmp_path, echo=lambda s: None)
    assert (tmp_path / "metrics.json").read_bytes() == (out / "metrics.json").read_bytes()
    assert (tmp_path / "report.md").read_bytes() == (out / "report.md").read_bytes()


def test_prove_skips_dev_drives_listed_in_split(tmp_path, monkeypatch, capsys):
    """SPEC §13.1: a dev drive is never in a headline number (the split file names it)."""
    import json as _json

    from sba.eval import prove as P
    drives = tmp_path / "drives"
    (drives / "01DEVDRIVE0000000000000000").mkdir(parents=True)
    (drives / "01DEVDRIVE0000000000000000" / "drive.json").write_text(_json.dumps(
        {"drive_id": "01DEVDRIVE0000000000000000", "provenance": "real", "source": "pwa"}))
    (drives / "01DEVDRIVE0000000000000000" / "labels.csv").write_text("drive_id\n")
    split = tmp_path / "split.json"
    split.write_text(_json.dumps({"dev": ["01DEVDRIVE0000000000000000"], "test": []}))
    monkeypatch.setenv("SBA_SPLIT", str(split))
    out = tmp_path / "out"
    assert P.main(["--drives-dir", str(drives), "--out", str(out), "--expected", str(tmp_path / "e.json")]) == 0
    text = capsys.readouterr().out
    assert "dev drive" in text and "no labelled real test drives yet" in text
    assert not out.exists()
