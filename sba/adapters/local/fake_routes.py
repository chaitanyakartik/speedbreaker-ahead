"""RouteProvider for the laptop and tests (SBA_ROUTES unset or `local`): no network, deterministic, SIMULATED.

Amazon Location is billed per request and needs AWS, so the local stack makes its own routes:
- **recorded-drive** (only when a Storage is given and a processed drive's `derived/<id>/track.json` passes within
  `SNAP_M` of both points, origin first): the drive's own GPS path (its accepted fixes only) between the two points,
  joined to them by straight connectors. Real geometry, but it is one past drive, not a route planner's answer.
- **SIMULATED** alternatives: a smooth arc from origin to destination, bowed sideways by a fixed fraction of the
  straight-line distance (left, right, nearly straight), with a gentle wiggle so it does not look ruled. These lines
  ignore the street grid.
Every route, recorded or synthetic, gets duration = its length / the one SIMULATED speed `SIM_SPEED_KMH`, so the
offline fake never favours a route for the way it was made (the recorded drive's own elapsed time is not used: it
holds stops and traffic the synthetic arcs could not have).
The provider's `source` is "SIMULATED": the page tags the routes as simulated whenever this adapter answers.
"""
from __future__ import annotations

import json
import math

from sba.core.ahead import enu_offset_m
from sba.core.navigate import fix_accepted

# bow as a fraction of the straight-line distance: what each synthetic alternative looks like.
SYNTH = (0.04, 0.20, -0.16)
SIM_SPEED_KMH = 18.0  # SIMULATED: one assumed city speed for every route this fake answers
SNAP_M = 300.0
STEP_M = 25.0


def path_m(line: list[list[float]]) -> float:
    """Length of a [lon, lat] polyline in metres."""
    tot = 0.0
    for (lo0, la0), (lo1, la1) in zip(line, line[1:]):
        e, n = enu_offset_m(la0, lo0, la1, lo1)
        tot += math.hypot(e, n)
    return tot


def arc(origin: tuple[float, float], dest: tuple[float, float], bow: float, wiggle: float = 0.015) -> list[list[float]]:
    """[lon, lat] points every ~STEP_M on a sideways-bowed arc from origin to dest (both (lat, lon))."""
    (la0, lo0), (la1, lo1) = origin, dest
    e, n = enu_offset_m(la0, lo0, la1, lo1)
    d = math.hypot(e, n)
    if d < 1e-6:
        return [[lo0, la0], [lo1, la1]]
    ue, un = e / d, n / d          # along
    pe, pn = -un, ue               # left of travel
    k_lat = 1.0 / 111_320.0
    k_lon = 1.0 / (111_320.0 * math.cos(math.radians(la0)))
    steps = max(8, int(d * (1 + abs(bow)) / STEP_M))
    out = []
    for i in range(steps + 1):
        t = i / steps
        side = bow * d * math.sin(math.pi * t) + wiggle * d * math.sin(3 * math.pi * t)
        xe, xn = ue * d * t + pe * side, un * d * t + pn * side
        out.append([round(lo0 + xe * k_lon, 7), round(la0 + xn * k_lat, 7)])
    out[-1] = [lo1, la1]
    return out


class LocalRoutes:
    source = "SIMULATED"

    def __init__(self, storage=None):
        self.storage = storage
        self._tracks: dict[str, list[tuple]] = {}

    def _recorded_tracks(self) -> list[tuple[str, list[tuple]]]:
        if self.storage is None:
            return []
        try:
            keys = [k for k in self.storage.list("derived/") if k.endswith("/track.json")]
        except Exception:  # noqa: BLE001
            return []
        out = []
        for k in keys:
            if k not in self._tracks:
                try:
                    tr = json.loads(self.storage.get_bytes(k))
                    fx = [(float(f[0]), float(f[1]), float(f[2])) for f in tr.get("fixes") or []
                          if fix_accepted(f) and f[0] is not None]
                except Exception:  # noqa: BLE001
                    fx = []
                self._tracks[k] = fx
            out.append((k.split("/")[1], self._tracks[k]))
        return out

    def _recorded(self, origin, dest) -> dict | None:
        best = None
        for drive_id, fx in self._recorded_tracks():
            if len(fx) < 2:
                continue
            do = [math.hypot(*enu_offset_m(origin[0], origin[1], f[1], f[2])) for f in fx]
            dd = [math.hypot(*enu_offset_m(dest[0], dest[1], f[1], f[2])) for f in fx]
            i = min(range(len(fx)), key=do.__getitem__)
            if do[i] > SNAP_M:
                continue
            later = [j for j in range(i + 1, len(fx)) if dd[j] <= SNAP_M]
            if not later:
                continue
            j = min(later, key=dd.__getitem__)
            cost = do[i] + dd[j]
            if best is None or cost < best[0]:
                best = (cost, drive_id, fx, i, j, do[i], dd[j])
        if best is None:
            return None
        _, drive_id, fx, i, j, _, _ = best
        line = [[origin[1], origin[0]]] + [[f[2], f[1]] for f in fx[i:j + 1]] + [[dest[1], dest[0]]]
        dist = path_m(line)
        return {"polyline": line, "distance_m": dist, "duration_s": dist / (SIM_SPEED_KMH / 3.6), "via": "a recorded drive",
                "geometry": "recorded-drive", "drive_id": drive_id}

    def routes(self, origin: tuple[float, float], dest: tuple[float, float], max_alternatives: int = 2) -> list[dict]:
        out = []
        rec = self._recorded(origin, dest)
        if rec:
            out.append(rec)
        for bow in SYNTH[1:] if rec else SYNTH:
            line = arc(origin, dest, bow)
            dist = path_m(line)
            out.append({"polyline": line, "distance_m": dist, "duration_s": dist / (SIM_SPEED_KMH / 3.6), "via": None,
                        "geometry": "SIMULATED"})
        return out[:1 + max_alternatives]
