"""`make tune` (tools/tune.py) and the split loader (sba/eval/split.py) on SIMULATED drives in a temp dir.

Everything here is SIMULATED: synthetic drives, labels derived from the generator's ground truth, ratings derived from
the synthetic hump heights. Real tuning refuses SIMULATED drives; these tests pass `allow_simulated=True`, which only
tests use. Nothing is written into the real data/.
"""
import csv
import gzip
import json
import sys
from pathlib import Path

import pytest

from sba.config import REPO_ROOT, load_params
from sba.eval.split import SplitError, check_dev, load_split
from sba.sim.synth_drive import make_drive

sys.path.insert(0, str(REPO_ROOT / "tools"))
import tune  # noqa: E402

HUMPS = [{"at_m": 120.0, "rise_m": 0.05}, {"at_m": 260.0, "rise_m": 0.08}, {"at_m": 400.0, "rise_m": 0.12}]
SPEC = {"route": [["straight", 520.0]], "speed_kmh": 25.0, "humps": HUMPS,
        "others": [{"at_m": 330.0, "len_m": 0.5, "height_m": -0.04, "track": "left"}]}
RATING_BY_RISE = {0.05: "1", 0.08: "2", 0.12: "3"}  # SIMULATED ratings, derived from the synthetic hump heights
SMALL_GRID = {"events.k_sigma": [3.0, 4.0], "events.T_min_mps2": [1.2, 1.5]}


def _write(root: Path, drive, chunks, truth, ratings=True):
    d = root / drive["drive_id"]
    d.mkdir(parents=True)
    (d / "drive.json").write_text(json.dumps(drive))
    for ch in chunks:
        with gzip.open(d / f"chunk-{ch['seq']:05d}.json.gz", "wt") as fh:
            json.dump(ch, fh)
    breakers = iter(sorted(HUMPS, key=lambda h: h["at_m"]))  # fwd drive: truth time order = chainage order
    with open(d / "labels.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["drive_id", "pass_dir", "t_video_s", "t_ms", "catalog_id", "class", "rating", "labeller", "note"])
        for k, t in enumerate(truth):
            rating = RATING_BY_RISE[next(breakers)["rise_m"]] if t["class"] == "breaker" else ""
            w.writerow([drive["drive_id"], "fwd", f"{k}.0", t["t_ms"], "", t["class"], rating if ratings else "",
                        "SIMULATED", "SIMULATED"])
    return d


@pytest.fixture(scope="module")
def sim_drives(tmp_path_factory):
    root = tmp_path_factory.mktemp("drives")
    ids = []
    for seed, speed in ((5, 25.0), (6, 30.0)):
        drive, chunks, truth = make_drive(dict(SPEC, speed_kmh=speed), seed)
        _write(root, drive, chunks, truth)
        ids.append(drive["drive_id"])
    return root, ids


def _split(tmp_path, dev, test=(), name="split.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"dev": list(dev), "test": list(test), "written_at": "SIMULATED", "note": "test"}))
    return p


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.stat().st_mtime_ns for p in root.rglob("*")}


# ---------------- split ----------------
def test_split_loader_refusals(tmp_path):
    with pytest.raises(SplitError, match="not found"):
        load_split(tmp_path / "nope.json")
    with pytest.raises(SplitError, match="both dev and test"):
        load_split(_split(tmp_path, ["A"], ["A"]))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"dev": "A", "test": []}))
    with pytest.raises(SplitError, match="list"):
        load_split(bad)
    s = load_split(_split(tmp_path, ["A", "B"], ["C"]))
    assert check_dev(s, ["A"]) == ["A"]
    with pytest.raises(SplitError, match="TEST drive"):
        check_dev(s, ["C"])
    with pytest.raises(SplitError, match="not in the split"):
        check_dev(s, ["Z"])


def test_example_split_is_an_empty_template():
    ex = json.loads((REPO_ROOT / "data" / "split.example.json").read_text())
    assert ex["dev"] == [] and ex["test"] == [] and "written_at" in ex and "note" in ex


# ---------------- grid ----------------
def test_grid_runs_marks_default_and_writes_nothing(tmp_path, sim_drives):
    root, ids = sim_drives
    split = _split(tmp_path, ids, ["SOME-TEST-LAP"])
    before = _tree(root), _tree(tmp_path)
    params = load_params()
    rep = tune.tune(split, root, params, None, raw_root=None, allow_simulated=True, echo=lambda *_: None)
    assert (_tree(root), _tree(tmp_path)) == before
    rows = rep["rows"]
    assert len(rows) == 4 * 3 * 3  # the default grid holds the params in use, so no extra row
    defaults = [r for r in rows if r["is_default"]]
    assert len(defaults) == 1
    assert defaults[0]["overrides"] == {"events.k_sigma": 4.0, "events.T_min_mps2": 1.2, "masks.brake_hf_min_frac": 0.3}
    assert rep["simulated"] and "SIMULATED" in rep["banner"] and tune.BANNER in rep["banner"]
    assert all(r["n_breaker_labels"] == 2 * len(HUMPS) for r in rows)
    # the sort: every row meeting the precision target comes before every row that does not
    meets = [tune.meets_precision(r) for r in rows]
    assert meets == sorted(meets, reverse=True)
    lines = []
    tune.print_report(rep, echo=lines.append)
    text = "\n".join(lines)
    assert text.startswith("== " + tune.BANNER) and "SIMULATED" in lines[0] and "* " in text
    assert "SUGGESTION" in text
    # severity: every scored pair carries a SIMULATED rating 1-3 and a grade 1-3
    sv = rep["severity"]
    assert sum(sum(r.values()) for r in sv["table"].values()) == len(sv["pairs"])
    assert all(p["rating"] in (1, 2, 3) and p["grade"] in (1, 2, 3) for p in sv["pairs"])


def test_test_drives_are_never_opened(tmp_path, sim_drives):
    root, ids = sim_drives
    junk = tmp_path / "drives"
    junk.mkdir()
    for did in ids[:1]:
        (junk / did).symlink_to(root / did, target_is_directory=True)
    (junk / "TESTLAP").mkdir()
    (junk / "TESTLAP" / "drive.json").write_text("{ not json")  # would raise if anything read it
    split = _split(tmp_path, ids[:1], ["TESTLAP"])
    rep = tune.tune(split, junk, load_params(), SMALL_GRID, allow_simulated=True, echo=lambda *_: None)
    assert rep["drives"] == ids[:1]


def test_refusals(tmp_path, sim_drives):
    root, ids = sim_drives
    params = load_params()
    q = dict(echo=lambda *_: None)
    with pytest.raises(tune.Refused, match="simulated"):  # real tuning (the default) refuses SIMULATED drives
        tune.tune(_split(tmp_path, ids), root, params, SMALL_GRID, **q)
    with pytest.raises(tune.Refused, match="TEST drive"):
        tune.tune(_split(tmp_path, ids[:1], ids[1:]), root, params, SMALL_GRID, only=[ids[1]],
                  allow_simulated=True, **q)
    with pytest.raises(tune.Refused, match="not in the split"):
        tune.tune(_split(tmp_path, ids[:1]), root, params, SMALL_GRID, only=[ids[1]], allow_simulated=True, **q)
    with pytest.raises(tune.Refused, match="not found"):
        tune.tune(tmp_path / "missing.json", root, params, SMALL_GRID, allow_simulated=True, **q)
    with pytest.raises(tune.Refused, match="both dev and test"):
        tune.tune(_split(tmp_path, ids, ids[:1]), root, params, SMALL_GRID, allow_simulated=True, **q)
    with pytest.raises(tune.Refused, match="empty"):
        tune.tune(_split(tmp_path, []), root, params, SMALL_GRID, allow_simulated=True, **q)
    with pytest.raises(tune.Refused, match="not in the params"):
        tune.tune(_split(tmp_path, ids), root, params, {"events.k_sgima": [3.0]}, allow_simulated=True, **q)


def test_grid_without_the_default_gets_a_default_row(tmp_path, sim_drives):
    root, ids = sim_drives
    rep = tune.tune(_split(tmp_path, ids[:1]), root, load_params(), {"events.k_sigma": [3.0, 5.0]},
                    allow_simulated=True, echo=lambda *_: None)
    assert len(rep["rows"]) == 3
    assert [r["overrides"] for r in rep["rows"] if r["is_default"]] == [{"events.k_sigma": 4.0}]


def test_cli_refuses_simulated_and_writes_out_only_when_asked(tmp_path, sim_drives, capsys):
    root, ids = sim_drives
    split = _split(tmp_path, ids[:1])
    out = tmp_path / "report.json"
    rc = tune.main(["--split", str(split), "--drives-dir", str(root), "--out", str(out)])
    assert rc == 2 and "simulated" in capsys.readouterr().err and not out.exists()
    rc = tune.main(["--split", str(split), "--drives-dir", str(root), "--out", str(REPO_ROOT / "sba/params/x.json")])
    assert rc == 2 and not (REPO_ROOT / "sba/params/x.json").exists()


# ---------------- cut points ----------------
def test_suggest_cuts_constructed():
    qr = [(1.0, 1), (1.5, 1), (2.0, 1), (3.5, 2), (4.0, 2), (6.0, 3), (7.0, 3)]
    s = tune.suggest_cuts(qr, (3.0, 4.8))
    assert (s["c2_mps2"], s["c3_mps2"], s["agree"], s["n"]) == (2.75, 5.0, 7, 7)
    assert s["current_agree"] == 7
    assert s["as_params"] == {"severity.J_star": 2.75, "severity.grade2_mult": 1.0, "severity.grade3_mult": 1.818}
    # ratings that disagree with the current cuts move the suggestion
    qr2 = [(2.0, 1), (2.5, 1), (2.8, 2), (3.2, 2), (3.4, 3), (5.0, 3)]
    s2 = tune.suggest_cuts(qr2, (3.0, 4.8))
    assert (s2["c2_mps2"], s2["c3_mps2"], s2["agree"]) == (2.65, 3.3, 6)
    assert s2["current_agree"] < 6
    # one rating level only: every pair agrees; the tie-break keeps the cuts nearest the current ones
    s3 = tune.suggest_cuts([(4.0, 2), (4.2, 2)], (3.0, 4.8))
    assert s3["agree"] == 2 and s3["c2_mps2"] <= 4.0 < s3["c3_mps2"]
    assert tune.suggest_cuts([], (3.0, 4.8)) is None


def test_cut_rule_matches_grade_of():
    from sba.core.severity.table import grade_of
    sv = load_params()["severity"]
    c2, c3 = sv["J_star"] * sv["grade2_mult"], sv["J_star"] * sv["grade3_mult"]
    for q in (0.5, c2 - 1e-9, c2, (c2 + c3) / 2, c3, c3 + 1.0):
        assert tune._grade(q, c2, c3) == grade_of(q, sv)
