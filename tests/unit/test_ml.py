"""The ML side model (sba/core/detect/ml.py; results/ml-2026-12-20): pure predict, the shipped model file, run.py's ml_p."""
import math

from sba.core.detect import ml
from sba.core.detect.run import detect_drive
from sba.sim.synth_drive import make_drive
from sba.config import load_params

P = load_params()
P["classify"]["breaker_min_jolt_mps2"] = 0.0  # SIMULATED humps are gentler than real breakers (see test_detect_drive)
STRAIGHT = [["straight", 400.0]]

MODEL = {"features": list(ml.FEATURES), "means": [1.0, 0.2, 3.0, 1.0, 2.0], "scales": [0.5, 0.1, 1.0, 0.5, 0.5],
         "weights": [1.0, -1.0, 0.5, 0.0, -0.5], "bias": -1.0, "threshold": 0.2, "version": "test-v1"}


def det(hl=1.5, hf=0.1, jp=4.0, jr=1.2, v=math.exp(2.0)):
    return {"speed_mps": v, "features": {"hit_len_m": hl, "hf_frac": hf, "jolt_peak": jp, "jolt_rms": jr}}


def test_known_vector_known_probability():
    # z = -1 + 1*(1.5-1)/0.5 - 1*(0.1-0.2)/0.1 + 0.5*(4-3)/1 + 0 - 0.5*(2-2)/0.5 = -1 + 1 + 1 + 0.5 = 1.5
    assert ml.predict(det(), MODEL) == round(1 / (1 + math.exp(-1.5)), 4) == 0.8176
    assert ml.feature_vector(det()) == [1.5, 0.1, 4.0, 1.2, 2.0]


def test_speed_floor_and_nulls():
    assert ml.feature_vector(det(v=0.0))[4] == math.log(8.0 / 3.6)
    assert ml.predict(det(hf=None), MODEL) is None
    assert ml.predict({"speed_mps": None, "features": det()["features"]}, MODEL) is None
    assert ml.predict(det(), None) is None


def test_extreme_scores_do_not_overflow():
    assert ml.predict(det(hl=1e6), MODEL) == 1.0
    assert ml.predict(det(hl=-1e6), MODEL) == 0.0


def test_shipped_model_loads_and_is_complete():
    m = ml.load_model()
    assert m is not None and m["features"] == list(ml.FEATURES)
    assert len(m["means"]) == len(m["scales"]) == len(m["weights"]) == 5 and 0 < m["threshold"] < 1
    assert len(m["trained_on"]) == 4 and m["created"] == "2026-12-20"
    ev = m["evaluation"]
    assert {"rule", "model", "gbt"} <= set(ev) and ev["main_breakers"] == 10
    assert ev["gbt"]["name"] == "Gradient-boosted trees" and "not used in the pipeline" in ev["gbt"]["note"]
    for arm in ("rule", "model", "gbt"):
        assert ev[arm]["MAIN"]["tp"] + ev[arm]["MAIN"]["fn"] == 10


def test_run_attaches_ml_p_without_changing_classes():
    spec = {"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 250.0}], "chunk_ms": 15000.0, "gyro": False,
            "linear": False}
    drive, chunks, _ = make_drive(spec, 8)
    _, _, with_model = detect_drive(drive, chunks, {**P, "_ml_model": MODEL})
    _, _, without = detect_drive(drive, chunks, {**P, "_ml_model": None})
    assert with_model and all("ml_p" in d for d in with_model)
    assert all(d["ml_p"] is None or 0.0 <= d["ml_p"] <= 1.0 for d in with_model)
    assert any(d["ml_p"] is not None for d in with_model)
    assert all(d["ml_p"] is None for d in without)
    assert [d["class"] for d in with_model] == [d["class"] for d in without]
    _, _, shipped = detect_drive(drive, chunks, P)  # the default path loads sba/params/ml_model.json
    assert all("ml_p" in d for d in shipped)
    assert all(d["ml_version"] == MODEL["version"] for d in with_model)
    assert all(d["ml_version"] is None for d in without)
    assert all(d["ml_version"] == ml.load_model()["version"] for d in shipped)
