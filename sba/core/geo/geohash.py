"""Geohash encode/decode and the cells a point +-r metres touches (SPEC §9.4: 1-4 gh6 cells for +-20 m). Pure."""
from __future__ import annotations

import math

_B32 = "0123456789bcdefghjkmnpqrstuvwxyz"
R_EARTH_M = 6371008.8


def encode(lat: float, lon: float, precision: int = 6) -> str:
    lat_lo, lat_hi, lon_lo, lon_hi = -90.0, 90.0, -180.0, 180.0
    out, bit, ch, even = [], 0, 0, True
    while len(out) < precision:
        if even:
            mid = (lon_lo + lon_hi) / 2
            if lon >= mid:
                ch, lon_lo = (ch << 1) | 1, mid
            else:
                ch, lon_hi = ch << 1, mid
        else:
            mid = (lat_lo + lat_hi) / 2
            if lat >= mid:
                ch, lat_lo = (ch << 1) | 1, mid
            else:
                ch, lat_hi = ch << 1, mid
        even = not even
        bit += 1
        if bit == 5:
            out.append(_B32[ch])
            bit, ch = 0, 0
    return "".join(out)


def decode_bbox(gh: str) -> tuple[float, float, float, float]:
    """(lat_lo, lat_hi, lon_lo, lon_hi) of a cell."""
    lat_lo, lat_hi, lon_lo, lon_hi = -90.0, 90.0, -180.0, 180.0
    even = True
    for c in gh:
        v = _B32.index(c)
        for i in range(4, -1, -1):
            b = (v >> i) & 1
            if even:
                mid = (lon_lo + lon_hi) / 2
                lon_lo, lon_hi = (mid, lon_hi) if b else (lon_lo, mid)
            else:
                mid = (lat_lo + lat_hi) / 2
                lat_lo, lat_hi = (mid, lat_hi) if b else (lat_lo, mid)
            even = not even
    return lat_lo, lat_hi, lon_lo, lon_hi


def decode(gh: str) -> tuple[float, float]:
    a, b, c, d = decode_bbox(gh)
    return (a + b) / 2, (c + d) / 2


def cells_around(lat: float, lon: float, radius_m: float = 20.0, precision: int = 6) -> list[str]:
    """Sorted distinct cells touched by the square lat/lon +- radius_m (1, 2 or 4 cells when radius < cell size)."""
    dlat = radius_m / (math.pi / 180.0 * R_EARTH_M)
    dlon = dlat / max(math.cos(math.radians(lat)), 1e-6)
    cells = {encode(lat + sy * dlat, lon + sx * dlon, precision) for sy in (-1, 1) for sx in (-1, 1)}
    return sorted(cells)


def gh6(lat: float, lon: float) -> str:
    return encode(lat, lon, 6)


def gh7(lat: float, lon: float) -> str:
    return encode(lat, lon, 7)
