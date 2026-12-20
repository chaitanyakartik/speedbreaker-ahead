"""Direction tests (SPEC §9.3). Pure."""
from __future__ import annotations

import math

from sba.core.ahead import circ_diff_deg, enu_offset_m

__all__ = ["circ_diff_deg", "circ_mean_deg", "same_direction", "opposite_direction", "dir8", "bearing_deg",
           "dist_m"]


def circ_mean_deg(headings: list[float]) -> float | None:
    """Circular mean in [0, 360); None for an empty list or a perfectly balanced set."""
    if not headings:
        return None
    s = sum(math.sin(math.radians(h)) for h in headings)
    c = sum(math.cos(math.radians(h)) for h in headings)
    if abs(s) < 1e-12 and abs(c) < 1e-12:
        return None
    return math.degrees(math.atan2(s, c)) % 360.0


def same_direction(a: float, b: float, max_deg: float = 45.0) -> bool:
    return circ_diff_deg(a, b) <= max_deg


def opposite_direction(a: float, b: float, min_deg: float = 135.0) -> bool:
    return circ_diff_deg(a, b) >= min_deg


def dir8(heading: float) -> int:
    """Index hint only (SPEC §9.3); matching always uses the circular test."""
    return int(((heading + 22.5) % 360.0) // 45.0)


def bearing_deg(lat0: float, lon0: float, lat1: float, lon1: float) -> float:
    e, n = enu_offset_m(lat0, lon0, lat1, lon1)
    return math.degrees(math.atan2(e, n)) % 360.0


def dist_m(lat0: float, lon0: float, lat1: float, lon1: float) -> float:
    e, n = enu_offset_m(lat0, lon0, lat1, lon1)
    return math.hypot(e, n)
