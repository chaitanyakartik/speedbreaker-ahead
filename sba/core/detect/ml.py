"""The small ML model (SPEC §8.7 "logistic regression on the features plus ln v"; results/ml-2026-12-20).

Pure, plain `math` (no numpy needed to predict). It only adds a probability `ml_p` to each detection: the map's breaker
rule (classify.is_breaker) stays the gate. The fit lives in results/ml-2026-12-20/fit_ml.py and writes
sba/params/ml_model.json.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

MODEL_PATH = Path(__file__).resolve().parents[2] / "params" / "ml_model.json"
FEATURES = ("hit_len_m", "hf_frac", "jolt_peak", "jolt_rms", "ln_v")
V_FLOOR_MPS = 8.0 / 3.6  # params masks.slow_kmh (8 km/h): the same floor features.compute uses for v


def feature_vector(det: dict) -> list[float] | None:
    """[hit_len_m, hf_frac, jolt_peak, jolt_rms, ln_v] from a detection dict (SPEC §14.4), or None if any is null."""
    f = det.get("features") or {}
    v = det.get("speed_mps")
    xs = [f.get("hit_len_m"), f.get("hf_frac"), f.get("jolt_peak"), f.get("jolt_rms")]
    if v is None or any(x is None for x in xs):
        return None
    out = [float(x) for x in xs] + [math.log(max(float(v), V_FLOOR_MPS))]
    return out if all(math.isfinite(x) for x in out) else None


def predict_vec(x: list[float], model: dict) -> float:
    z = float(model["bias"])
    for xi, m, s, w in zip(x, model["means"], model["scales"], model["weights"]):
        z += w * (xi - m) / s
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def predict(det: dict, model: dict | None) -> float | None:
    """ml_p for one detection, rounded to 4 decimals; None without a model or with a null feature."""
    if not model:
        return None
    x = feature_vector(det)
    if x is None:
        return None
    return round(predict_vec(x, model), 4)


def version_of(model: dict | None) -> str | None:
    """The model's `version` (stored beside ml_p so values from different fits can be told apart)."""
    return str(model["version"]) if model and model.get("version") else None


@lru_cache(maxsize=1)
def load_model(path: str | None = None) -> dict | None:
    """The shipped model, or None if the file is missing or unreadable (ml_p is then null; detection is unchanged)."""
    try:
        m = json.loads(Path(path or MODEL_PATH).read_text())
    except (OSError, ValueError):
        return None
    if list(m.get("features") or []) != list(FEATURES):
        return None
    return m
