"""Navigate: score alternative car routes by speed breakers and road quality (docs/CONTRACTS.md §15). Pure.

- Coverage (`mapped_frac`): the share of the route's `SAMPLE_M` steps whose midpoint lies within `DRIVEN_NEAR_M` of a
  recorded drive track (the accepted fixes of processed drives' `track.json`, joined into segments by `DrivenGrid`).
  A road nobody has driven has no breaker data: "0 breakers" there means "unknown", not "none".
- Breakers (from the published pack; real or SIMULATED as the pack's `provenance` says): pack entries with
  `t == "breaker"` within `BREAKER_NEAR_M` of the route polyline whose travel heading `hd` is within `HEADING_TOL_DEG`
  of the route's bearing at the closest point (a breaker is mapped per direction of travel), and whose closest point
  on the route is on the driven part. Each pack id counts once per route. Never extrapolated to the undriven part.
- Road quality (SIMULATED, sba/sim/road_quality.py): sampled at the midpoint of every `SAMPLE_M` step along the route;
  `quality_mean` = length-weighted mean (0..10), `poor_km` = km whose sample is under `POOR_BELOW`.
- Score (lower is better), in minutes:
      base  = duration_min + W_POOR_KM_MIN * poor_km
      score = base + W_BREAKER_MIN * breakers      (a route with mapped_frac >= MAPPED_MIN_FRAC: "driven")
      score = base                                 (a route less than half driven: breakers not scored)
  `recommended`: the driven route with the lowest score (tie: shorter duration). An undriven route is recommended only
  when its base beats the base of EVERY driven route (so it never wins on a breaker count it does not have); with no
  driven route at all, the lowest base wins. The weights, 30 m and 0.5 are design choices for the demo, not measured.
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
DRIVEN_NEAR_M = 30.0     # a route sample this close to a recorded drive track counts as driven (design choice)
MAPPED_MIN_FRAC = 0.5    # below this share driven, a route is not ranked on breakers (design choice)
DRIVEN_CELL_M = 30.0     # DrivenGrid cell size (= DRIVEN_NEAR_M, so a lookup reads the 3 x 3 cells around a point)
DENSIFY_M = 5.0          # track segments are rasterised as points this far apart
MAX_JOIN_M = 100.0       # consecutive accepted fixes further apart than this are not joined (a GPS gap, not a road)

FORMULA = ("score = duration_min + 3.0 * poor_km + 1.0 * breakers (minutes; lower is better); breakers count only on "
           "routes at least half driven, and a less-driven route wins only if its time + quality beats every driven one")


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


def fix_accepted(f) -> bool:
    """A track.json fix row [t, lat, lon, acc, speed, heading, accepted, seg_break_before] with a position that the
    detector accepted (rows shorter than 7 columns predate the flag and count as accepted)."""
    return (isinstance(f, (list, tuple)) and len(f) >= 3 and f[1] is not None and f[2] is not None
            and (len(f) < 7 or bool(f[6])))


def track_segments(fixes: list) -> list[list[tuple[float, float]]]:
    """Runs of consecutive accepted fixes as (lat, lon) lists: split at a rejected fix and at `seg_break_before`."""
    out: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] | None = None
    for f in fixes or []:
        if not fix_accepted(f):
            cur = None
            continue
        try:
            pt = (float(f[1]), float(f[2]))
        except (TypeError, ValueError):
            cur = None
            continue
        if cur is None or (len(f) >= 8 and f[7]):
            cur = []
            out.append(cur)
        cur.append(pt)
    return out


class DrivenGrid:
    """Where recorded drives went: track points (segments rasterised every DENSIFY_M, never across a gap over
    MAX_JOIN_M) bucketed in DRIVEN_CELL_M cells of a local equirectangular frame. `is_driven` = some point within
    DRIVEN_NEAR_M. Built once per process by the API and extended as new drives appear."""

    def __init__(self, near_m: float = DRIVEN_NEAR_M, cell_m: float = DRIVEN_CELL_M):
        self.near_m, self.cell_m = near_m, cell_m
        self.cells: dict[tuple[int, int], set[tuple[int, int]]] = {}
        self.n_tracks = 0
        self._kx: float | None = None

    def _xy(self, lat: float, lon: float) -> tuple[float, float]:
        if self._kx is None:  # the frame is fixed by the first point; fine across a city
            self._kx = 111_320.0 * math.cos(math.radians(lat))
        return lon * self._kx, lat * 111_320.0

    def _add_xy(self, x: float, y: float) -> None:
        self.cells.setdefault((math.floor(x / self.cell_m), math.floor(y / self.cell_m)), set()).add(
            (round(x), round(y)))

    def add_fixes(self, fixes: list) -> None:
        for seg in track_segments(fixes):
            prev = None
            for lat, lon in seg:
                x, y = self._xy(lat, lon)
                if prev is not None:
                    d = math.hypot(x - prev[0], y - prev[1])
                    if d <= MAX_JOIN_M:
                        k = int(d // DENSIFY_M)
                        for i in range(1, k + 1):
                            f = i * DENSIFY_M / d
                            self._add_xy(prev[0] + (x - prev[0]) * f, prev[1] + (y - prev[1]) * f)
                self._add_xy(x, y)
                prev = (x, y)
        self.n_tracks += 1

    def is_driven(self, lat: float, lon: float) -> bool:
        if not self.cells:
            return False
        x, y = self._xy(lat, lon)
        cx, cy = math.floor(x / self.cell_m), math.floor(y / self.cell_m)
        r = math.ceil(self.near_m / self.cell_m)
        n2 = self.near_m * self.near_m
        for ix in range(cx - r, cx + r + 1):
            for iy in range(cy - r, cy + r + 1):
                for px, py in self.cells.get((ix, iy), ()):
                    if (px - x) ** 2 + (py - y) ** 2 <= n2:
                        return True
        return False


def mapped_frac(line: list[list[float]], is_driven, step_m: float = SAMPLE_M) -> float:
    """Length-weighted share of the route's `step_m` steps whose midpoint `is_driven(lat, lon)`."""
    cum = cumulative_m(line)
    total = cum[-1]
    if total <= 0:
        return 1.0 if is_driven(line[0][1], line[0][0]) else 0.0
    acc, s = 0.0, 0.0
    while s < total - 1e-9:
        seg = min(step_m, total - s)
        if is_driven(*point_at(line, cum, s + seg / 2.0)):
            acc += seg
        s += seg
    return acc / total


def breakers_on_route(line: list[list[float]], hazards: list[dict], near_m: float = BREAKER_NEAR_M,
                      tol_deg: float = HEADING_TOL_DEG, is_driven=None) -> list[dict]:
    """Pack breakers on the route in the route's direction, ordered by distance along it. With `is_driven`, only
    those whose closest point on the route is on a driven part (the part the breaker data covers)."""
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
        if is_driven is not None and not is_driven(*point_at(line, cum, along)):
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


def base_of(duration_min: float, poor_km: float) -> float:
    """Time + SIMULATED quality only (what a route without breaker data is ranked on)."""
    return round(duration_min + W_POOR_KM_MIN * poor_km, 2)


def score_of(duration_min: float, n_breakers: int, poor_km: float) -> float:
    return round(duration_min + W_BREAKER_MIN * n_breakers + W_POOR_KM_MIN * poor_km, 2)


def pick_recommended(routes: list[dict]) -> dict | None:
    """The module docstring's rule: best driven route by score; an undriven one only if its base beats every driven
    route's base; no driven route at all: the lowest base."""
    if not routes:
        return None
    driven = [r for r in routes if r["breakers"]["scored"]]
    undriven = [r for r in routes if not r["breakers"]["scored"]]
    if not driven:
        return min(routes, key=lambda r: (r["base_score"], r["duration_min"], r["id"]))
    best = min(driven, key=lambda r: (r["score"], r["duration_min"], r["id"]))
    beat = [u for u in undriven if all(u["base_score"] < d["base_score"] for d in driven)]
    if beat:
        best = min(beat, key=lambda r: (r["base_score"], r["duration_min"], r["id"]))
    return best


def decimate(line: list[list[float]], max_points: int = MAX_POLYLINE_POINTS) -> list[list[float]]:
    if len(line) <= max_points:
        return line
    step = (len(line) - 1) / (max_points - 1)
    idx = sorted({round(i * step) for i in range(max_points)} | {len(line) - 1})
    return [line[i] for i in idx]


def score_routes(raw_routes: list[dict], hazards: list[dict], quality_fn, poor_below: float = 4.0,
                 is_driven=None) -> list[dict]:
    """Per route: id/label, distance, duration, mapped_frac, breakers, quality, base_score, score, polyline; exactly one
    `recommended`. `is_driven(lat, lon)` is the drive coverage (DrivenGrid.is_driven); None = treat every road as driven
    (pure tests only: the API always passes the coverage)."""
    out = []
    for i, r in enumerate(raw_routes):
        line = [[float(p[0]), float(p[1])] for p in r["polyline"]]
        frac = 1.0 if is_driven is None else mapped_frac(line, is_driven)
        brk = breakers_on_route(line, hazards, is_driven=is_driven)
        scored = frac >= MAPPED_MIN_FRAC
        q = sample_quality(line, quality_fn, poor_below=poor_below)
        dur_min = float(r["duration_s"]) / 60.0
        rid = chr(ord("A") + i)
        base = base_of(dur_min, q["poor_km"])
        out.append({"id": rid, "label": f"Route {rid}", "via": r.get("via"), "geometry": r.get("geometry"),
                    "drive_id": r.get("drive_id"),
                    "distance_km": round(float(r["distance_m"]) / 1000.0, 2), "duration_min": round(dur_min, 1),
                    "mapped_frac": round(frac, 3),
                    "breakers": {"count": len(brk), "positions": brk, "scored": scored},
                    "quality_mean": q["quality_mean"], "poor_km": q["poor_km"], "poor_stretches": q["poor_stretches"],
                    "base_score": base, "score": score_of(dur_min, len(brk), q["poor_km"]) if scored else base,
                    "ranked_by": "time+quality+breakers" if scored else "time+quality",
                    "polyline": decimate(line), "recommended": False})
    best = pick_recommended(out)
    if best is not None:
        best["recommended"] = True
    return out
