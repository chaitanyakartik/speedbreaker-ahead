"""Precision, recall and Wilson 95% intervals (SPEC §13.4)."""
from __future__ import annotations

import math

Z95 = 1.959963984540054  # two-sided 95% normal quantile


def wilson(k: int, n: int, z: float = Z95) -> tuple[float | None, float | None]:
    """Wilson score interval for k successes in n trials; (None, None) when n = 0."""
    if n <= 0:
        return None, None
    ph = k / n
    den = 1 + z * z / n
    centre = (ph + z * z / (2 * n)) / den
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"value": (k / n) if n else None, "k": k, "n": n, "wilson95": [lo, hi]}


def summarise(counts: list[dict]) -> dict:
    """Sum match_pass outputs (same tol) into breaker precision and recall with n and Wilson 95%."""
    tp = sum(c["tp"] for c in counts)
    fp = sum(c["fp"] for c in counts)
    nb = sum(c["n_breaker_labels"] for c in counts)
    on_other = sum(c["on_other"] for c in counts)
    return {"tp": tp, "fp": fp, "fn": nb - tp, "n_breaker_labels": nb, "on_other": on_other,
            "precision": rate(tp, tp + fp), "recall": rate(tp, nb)}
