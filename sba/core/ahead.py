"""The "ahead" test (SPEC §7.3). Mirrored in web/src/lib/ahead.ts; both run tests/vectors/ahead.json.

Pure: no I/O. Distances use a local equirectangular projection around the car (docs/CONTRACTS.md §7).
"""
from __future__ import annotations

import math

R_EARTH_M = 6371008.8
WARN_STATES = ("confirmed", "unconfirmed", "fading")


def circ_diff_deg(a: float, b: float) -> float:
    """Smallest absolute difference between two bearings, 0..180."""
    d = (a - b) % 360.0
    return 360.0 - d if d > 180.0 else d


def enu_offset_m(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    """East, north metres of (lat, lon) from (lat0, lon0)."""
    k = math.pi / 180.0 * R_EARTH_M
    return (lon - lon0) * k * math.cos(lat0 * math.pi / 180.0), (lat - lat0) * k


def along_cross(car_lat: float, car_lon: float, course_deg: float, lat: float, lon: float) -> tuple[float, float]:
    """Along-track (positive ahead) and signed cross-track (positive right) metres of a point from the car."""
    e, n = enu_offset_m(car_lat, car_lon, lat, lon)
    c = math.radians(course_deg)
    ue, un = math.sin(c), math.cos(c)  # unit vector of the course
    along = e * ue + n * un
    cross = e * un - n * ue
    return along, cross


def is_ahead(car: dict, hazard: dict, params: dict | None = None) -> dict:
    """car: {lat, lon, course_deg}; hazard: {lat, lon, hd, state}. Returns {ahead, along_m, cross_m, reason}."""
    p = params or {"max_along_m": 350.0, "max_cross_m": 25.0, "max_heading_deg": 45.0}
    along, cross = along_cross(car["lat"], car["lon"], car["course_deg"], hazard["lat"], hazard["lon"])
    out = {"ahead": False, "along_m": along, "cross_m": abs(cross), "reason": None}
    if hazard.get("state", "confirmed") not in WARN_STATES:
        out["reason"] = "state"
    elif not (0.0 < along <= p["max_along_m"]):
        out["reason"] = "along"
    elif abs(cross) > p["max_cross_m"]:
        out["reason"] = "cross"
    elif circ_diff_deg(car["course_deg"], hazard["hd"]) > p["max_heading_deg"]:
        out["reason"] = "heading"
    else:
        out["ahead"] = True
    return out
