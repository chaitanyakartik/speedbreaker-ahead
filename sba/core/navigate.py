"""Navigate: score alternative car routes by speed breakers and road quality (docs/CONTRACTS.md §15). Pure.

- Breakers (REAL): pack entries with `t == "breaker"` within `BREAKER_NEAR_M` of the route polyline whose travel heading
  `hd` is within `HEADING_TOL_DEG` of the route's bearing at the closest point (a breaker is mapped per direction of
  travel, so one crossed only in the other direction does not count). Each pack id counts once per route.
- Road quality (SIMULATED, sba/sim/road_quality.py): sampled at the midpoint of every `SAMPLE_M` step along the route;
  `quality_mean` = length-weighted mean (0..10), `poor_km` = km whose sample is under `POOR_BELOW`.
- Score (lower is better), in minutes:
      score = duration_min + W_BREAKER_MIN * breakers + W_POOR_KM_MIN * poor_km
  The weights are design choices for the demo (what a breaker or a km of poor road "costs" in minutes of patience),
  not measured values. The route with the lowest score is `recommended`; a tie goes to the shorter duration.
"""
from __future__ import annotations

import math

from sba.core.ahead import circ_diff_deg, enu_offset_m

BREAKER_NEAR_M = 20.0
HEADING_TOL_DEG = 45.0
SAMPLE_M = 50.0
W_BREAKER_MIN = 1.0
W_POOR_KM_MIN = 3.0
MAX_POLYLINE_POINTS = 2000  # the reply's polyline is evenly decimated to this; scoring uses every point

FORMULA = "score = duration_min + 1.0 * breakers + 3.0 * poor_km (minutes; lower is better)"


def _seg_len(a, b) -> float:
    e, n = enu_offset_m(a[1], a[0], b[1], b[0])
    return math.hypot(e, n)


def cumulative_m(line: list[list[float]]) -> list[float]:
    out = [0.0]
    for a, b in zip(line, line[1:]):
        out.append(out[-1] + _seg_len(a, b))
    return out


def point_at(line: list[list[float]], cum: list[float], s: float) -> tuple[float, float]:
    """(lat, lon) at distance s along the [lon, lat] polyline (linear inside a segment)."""
    if s <= 0:
        return line[0][1], line[0][0]
    lo, hi = 0, len(cum) - 1
    if s >= cum[hi]:
        return line[-1][1], line[-1][0]
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if cum[mid] <= s:
            lo = mid
        else:
            hi = mid
    seg = cum[hi] - cum[lo]
    f = 0.0 if seg <= 0 else (s - cum[lo]) / seg
    a, b = line[lo], line[hi]
    return a[1] + (b[1] - a[1]) * f, a[0] + (b[0] - a[0]) * f


def nearest_on_line(line: list[list[float]], cum: list[float], lat: float, lon: float) -> tuple[float, float, float]:
    """(distance m, along-route m, segment bearing deg) of the closest point of the polyline to (lat, lon)."""
    best = (math.inf, 0.0, 0.0)
    for i, (a, b) in enumerate(zip(line, line[1:])):
        # local metric frame at the point; good to well under a metre over a city-scale segment
        ax, ay = enu_offset_m(lat, lon, a[1], a[0])
        bx, by = enu_offset_m(lat, lon, b[1], b[0])
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 <= 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
        px, py = ax + t * dx, ay + t * dy
        d = math.hypot(px, py)
        if d < best[0]:
            brg = math.degrees(math.atan2(dx, dy)) % 360.0 if L2 > 0 else best[2]
            best = (d, cum[i] + t * math.sqrt(L2), brg)
    return best


def breakers_on_route(line: list[list[float]], hazards: list[dict], near_m: float = BREAKER_NEAR_M,
                      tol_deg: float = HEADING_TOL_DEG) -> list[dict]:
    """Pack breakers on the route in the route's direction, ordered by distance along it."""
    if len(line) < 2:
        return []
    cum = cumulative_m(line)
    lons = [p[0] for p in line]
    lats = [p[1] for p in line]
    pad_lat = near_m / 111_320.0 * 1.5
    pad_lon = pad_lat / max(0.2, math.cos(math.radians(lats[0])))
    box = (min(lats) - pad_lat, max(lats) + pad_lat, min(lons) - pad_lon, max(lons) + pad_lon)
    out, seen = [], set()
    for h in hazards:
        if h.get("t") != "breaker" or h.get("id") in seen:
            continue
        lat, lon = h.get("lat"), h.get("lon")
        if lat is None or lon is None or not (box[0] <= lat <= box[1] and box[2] <= lon <= box[3]):
            continue
        d, along, brg = nearest_on_line(line, cum, lat, lon)
        if d > near_m:
            continue
        hd = h.get("hd")
        if hd is not None and circ_diff_deg(float(hd), brg) > tol_deg:
            continue
        seen.add(h.get("id"))
        out.append({"id": h.get("id"), "lat": lat, "lon": lon, "at_km": round(along / 1000.0, 3),
                    "state": h.get("st"), "off_m": round(d, 1)})
    out.sort(key=lambda b: b["at_km"])
    return out


def sample_quality(line: list[list[float]], quality_fn, step_m: float = SAMPLE_M,
                   poor_below: float = 4.0) -> dict:
    """Length-weighted quality along the route: {"quality_mean", "poor_km", "poor_stretches": [[[lon, lat], ...]]}."""
    cum = cumulative_m(line)
    total = cum[-1]
    if total <= 0:
        lat, lon = line[0][1], line[0][0]
        q = quality_fn(lat, lon)
        return {"quality_mean": round(q, 2), "poor_km": 0.0, "poor_stretches": [], "n_samples": 1}
    acc = poor = 0.0
    stretches: list[list[list[float]]] = []
    cur: list[list[float]] | None = None
    s, n = 0.0, 0
    while s < total - 1e-9:
        seg = min(step_m, total - s)
        lat, lon = point_at(line, cum, s + seg / 2.0)
        q = quality_fn(lat, lon)
        acc += q * seg
        n += 1
        if q < poor_below:
            poor += seg
            a = point_at(line, cum, s)
            b = point_at(line, cum, s + seg)
            if cur is None:
                cur = [[round(a[1], 7), round(a[0], 7)]]
                stretches.append(cur)
            cur.append([round(b[1], 7), round(b[0], 7)])
        else:
            cur = None
        s += seg
    return {"quality_mean": round(acc / total, 2), "poor_km": round(poor / 1000.0, 3), "poor_stretches": stretches,
            "n_samples": n}


def score_of(duration_min: float, n_breakers: int, poor_km: float) -> float:
    return round(duration_min + W_BREAKER_MIN * n_breakers + W_POOR_KM_MIN * poor_km, 2)


def decimate(line: list[list[float]], max_points: int = MAX_POLYLINE_POINTS) -> list[list[float]]:
    if len(line) <= max_points:
        return line
    step = (len(line) - 1) / (max_points - 1)
    idx = sorted({round(i * step) for i in range(max_points)} | {len(line) - 1})
    return [line[i] for i in idx]


def score_routes(raw_routes: list[dict], hazards: list[dict], quality_fn, poor_below: float = 4.0) -> list[dict]:
    """Per route: id/label, distance, duration, breakers, quality, score, polyline; exactly one `recommended`."""
    out = []
    for i, r in enumerate(raw_routes):
        line = [[float(p[0]), float(p[1])] for p in r["polyline"]]
        brk = breakers_on_route(line, hazards)
        q = sample_quality(line, quality_fn, poor_below=poor_below)
        dur_min = float(r["duration_s"]) / 60.0
        rid = chr(ord("A") + i)
        out.append({"id": rid, "label": f"Route {rid}", "via": r.get("via"), "geometry": r.get("geometry"),
                    "drive_id": r.get("drive_id"),
                    "distance_km": round(float(r["distance_m"]) / 1000.0, 2), "duration_min": round(dur_min, 1),
                    "breakers": {"count": len(brk), "positions": brk},
                    "quality_mean": q["quality_mean"], "poor_km": q["poor_km"], "poor_stretches": q["poor_stretches"],
                    "score": score_of(dur_min, len(brk), q["poor_km"]), "polyline": decimate(line),
                    "recommended": False})
    if out:
        best = min(out, key=lambda r: (r["score"], r["duration_min"], r["id"]))
        best["recommended"] = True
    return out
