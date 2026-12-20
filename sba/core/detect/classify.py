"""Rules v1, levels 0 and 1 (SPEC §8.7, Tier 1). Breaker rule calibrated 2026-12-19 (results/calibration-2026-12-19)."""
from __future__ import annotations


def is_breaker(level: int, feats: dict, p: dict) -> bool:
    """The calibrated breaker rule: long (hit_len), smooth (hf_frac, when known) and strong (jolt_peak). Checked before
    the rough / rumble labels, as in the calibration, where it was applied to every detection whatever its label."""
    if level < 1:
        return False
    c = p["classify"]
    if feats.get("hit_len_m") is None or feats["hit_len_m"] < c["breaker_min_len_m"]:
        return False
    if feats.get("hf_frac") is not None and feats["hf_frac"] >= c["breaker_max_hf_frac"]:
        return False
    return (feats.get("jolt_peak") or 0.0) >= c.get("breaker_min_jolt_mps2", 0.0)


def classify(level: int, feats: dict, p: dict) -> tuple[str, float | None]:
    """Returns (class, class_conf). class_conf = share of the level-1 cues that agree with the chosen class; level 0
    has no cues (null)."""
    if level < 1:
        return "bump", None
    c = p["classify"]
    cues = [feats["hit_len_m"] >= c["breaker_min_len_m"]]
    if feats.get("hf_frac") is not None:  # off on the 25 Hz profile
        cues.append(feats["hf_frac"] < c["breaker_max_hf_frac"])
    cues.append((feats.get("jolt_peak") or 0.0) >= c.get("breaker_min_jolt_mps2", 0.0))
    if all(cues):
        return "breaker", 1.0
    return "bump_unknown", round(sum(1 for q in cues if not q) / len(cues), 4)
