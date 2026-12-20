"""SIMULATED road quality over Bengaluru, for the Navigate demo only. Not a measurement of any real road.

Why it exists: the app maps speed breakers from real drives, but it has no road-surface quality data yet (Tier 3 would
derive it from the same IMU drives: the rough_stretch detections and the passenger's road_good / road_bad taps). The
Navigate page still needs a quality number per route to show how a "best road" choice would use one, so this module
makes a stand-in: a deterministic synthetic field, the same on every machine and every run. Every API reply and every
screen that shows a value from here says "SIMULATED" (CLAUDE.md: never invent numbers).

The field (0 = very poor, 10 = very good):
- smooth value noise on three square grids (100 m, 400 m and 1600 m cells, in a local metric frame around central
  Bengaluru), each cell corner a pseudo-random value from a SHA-256 of (seed, grid, cell index) (never Python's salted
  `hash()`), smoothstep-interpolated inside a cell and summed with fixed weights;
- stretched around 6.6 (clamped to 0..10), then a few deliberately bad patches (Gaussian dips) are subtracted, so a demo route has
  something to avoid. The patch places are chosen for the demo; they are not claims about those roads.
"""
from __future__ import annotations

import hashlib
import math
import struct

SIMULATED = True
SEED = "sba-road-quality-v1"
REF_LAT, REF_LON = 12.9716, 77.5946  # the local frame's origin (central Bengaluru, the map's default centre)
_M_PER_DEG_LAT = 111_320.0
_M_PER_DEG_LON = _M_PER_DEG_LAT * math.cos(math.radians(REF_LAT))

# (cell size m, weight): the fine grid gives block-to-block variation, the coarse ones the neighbourhood character.
OCTAVES = ((100.0, 0.25), (400.0, 0.35), (1600.0, 0.40))
BASE_MID, BASE_GAIN = 6.6, 13.0  # noise 0.5 -> 6.6; the weighted sum is narrow, so it is stretched

# Demo patches: (name, lat, lon, radius m, depth). SIMULATED: placed so the preset routes cross some of them.
BAD_PATCHES = (
    ("demo patch: east of HAL / Old Airport Rd", 12.9550, 77.6850, 320.0, 5.5),
    ("demo patch: Marathahalli side", 12.9505, 77.7010, 380.0, 5.0),
    ("demo patch: Koramangala side", 12.9330, 77.6200, 350.0, 4.5),
    ("demo patch: Domlur side", 12.9610, 77.6390, 300.0, 4.5),
)

POOR_BELOW = 4.0  # a sample under this counts as "poor road" (a display threshold on the SIMULATED 0-10 scale)


def to_xy(lat: float, lon: float) -> tuple[float, float]:
    """Metres east, north of the frame origin (equirectangular; fine across a city)."""
    return (lon - REF_LON) * _M_PER_DEG_LON, (lat - REF_LAT) * _M_PER_DEG_LAT


def _corner(octave: int, ix: int, iy: int) -> float:
    """A value in [0, 1) for one grid corner, the same on every machine (SHA-256, not the salted built-in hash)."""
    h = hashlib.sha256(f"{SEED}|{octave}|{ix}|{iy}".encode()).digest()
    return struct.unpack(">Q", h[:8])[0] / 2.0 ** 64


def _smooth(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _noise(x: float, y: float, octave: int, cell: float) -> float:
    gx, gy = x / cell, y / cell
    ix, iy = math.floor(gx), math.floor(gy)
    fx, fy = _smooth(gx - ix), _smooth(gy - iy)
    a, b = _corner(octave, ix, iy), _corner(octave, ix + 1, iy)
    c, d = _corner(octave, ix, iy + 1), _corner(octave, ix + 1, iy + 1)
    return (a + (b - a) * fx) + ((c + (d - c) * fx) - (a + (b - a) * fx)) * fy


def quality(lat: float, lon: float) -> float:
    """SIMULATED road quality at a point, 0..10 (rounded to 0.01 so replies are stable across platforms)."""
    x, y = to_xy(lat, lon)
    v = sum(w * _noise(x, y, i, cell) for i, (cell, w) in enumerate(OCTAVES)) / sum(w for _, w in OCTAVES)
    q = BASE_MID + BASE_GAIN * (v - 0.5)
    for _, plat, plon, r, depth in BAD_PATCHES:
        px, py = to_xy(plat, plon)
        d2 = (x - px) ** 2 + (y - py) ** 2
        q -= depth * math.exp(-d2 / (2.0 * r * r))
    return round(min(10.0, max(0.0, q)), 2)
