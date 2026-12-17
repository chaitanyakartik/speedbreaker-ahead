"""Rules v1, levels 0 and 1 (SPEC §8.7, Tier 1)."""
from __future__ import annotations


def classify(level: int, feats: dict, p: dict) -> tuple[str, float | None]:
    """Returns (class, class_conf). class_conf = share of the level-1 cues that agree with the chosen class; level 0
    has no cues (null)."""
    if level < 1:
        return "bump", None
    c = p["classify"]
    cues = [feats["hit_len_m"] >= c["breaker_min_len_m"]]
    if feats.get("hf_frac") is not None:  # off on the 25 Hz profile
        cues.append(feats["hf_frac"] < c["breaker_max_hf_frac"])
    if all(cues):
        return "breaker", 1.0
    return "bump_unknown", round(sum(1 for q in cues if not q) / len(cues), 4)
