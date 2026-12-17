"""Per-pass time matching (SPEC §13.4): |t_det - t_label| <= tol, one-to-one, greedy by smallest gap.

Semantics (stated in every report):
- Only detections whose class is in `det_classes` (default: breaker) are matched; all labels take part.
- A breaker-class detection matched to a breaker label is a true positive.
- One matched to an `other`, `rumble` or `seen_not_crossed` label is a don't-care: counted separately, never a false
  alarm (SPEC §13.2).
- One matched to a `pothole` label, or matched to nothing (including a second detection on a label already taken),
  is a false alarm.
- Recall = breaker labels matched by a breaker-class detection / breaker labels.
"""
from __future__ import annotations

DONT_CARE = ("other", "rumble", "seen_not_crossed")


def greedy_pairs(det_t_ms: list[float], label_t_ms: list[float], tol_s: float) -> list[tuple[int, int, float]]:
    """All (det index, label index, gap_s) pairs within tol, chosen one-to-one by smallest gap first."""
    cand = []
    for i, td in enumerate(det_t_ms):
        for j, tl in enumerate(label_t_ms):
            g = abs(float(td) - float(tl)) / 1000.0
            if g <= tol_s:
                cand.append((g, i, j))
    cand.sort()
    used_d, used_l, out = set(), set(), []
    for g, i, j in cand:
        if i in used_d or j in used_l:
            continue
        used_d.add(i)
        used_l.add(j)
        out.append((i, j, g))
    return out


def match_pass(detections: list[dict], labels: list[dict], tol_s: float = 1.0,
               det_classes: tuple[str, ...] = ("breaker",)) -> dict:
    """detections: dicts with t_ms, class. labels: dicts with t_ms, class. Returns counts and the pairing."""
    dets = [d for d in detections if d.get("class") in det_classes]
    pairs = greedy_pairs([d["t_ms"] for d in dets], [lb["t_ms"] for lb in labels], tol_s)
    tp = fp = on_other = 0
    matched_breaker_labels = set()
    rows = []
    det_matched = {i: (j, g) for i, j, g in pairs}
    for i, d in enumerate(dets):
        if i in det_matched:
            j, g = det_matched[i]
            lc = labels[j].get("class")
            if lc == "breaker":
                tp += 1
                matched_breaker_labels.add(j)
                outcome = "tp"
            elif lc in DONT_CARE:
                on_other += 1
                outcome = "on_other"
            else:
                fp += 1
                outcome = "fp"
            rows.append({"det": d.get("det_id"), "t_ms": d["t_ms"], "label_idx": j, "label_class": lc,
                         "gap_s": round(g, 3), "outcome": outcome})
        else:
            fp += 1
            rows.append({"det": d.get("det_id"), "t_ms": d["t_ms"], "label_idx": None, "label_class": None,
                         "gap_s": None, "outcome": "fp"})
    n_breaker = sum(1 for lb in labels if lb.get("class") == "breaker")
    missed = [j for j, lb in enumerate(labels) if lb.get("class") == "breaker" and j not in matched_breaker_labels]
    return {"tol_s": tol_s, "tp": tp, "fp": fp, "fn": len(missed), "n_breaker_labels": n_breaker,
            "n_detections": len(dets), "on_other": on_other, "missed_label_idx": missed, "rows": rows}
