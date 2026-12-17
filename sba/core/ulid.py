"""ULID encoding (Crockford base32: 48-bit ms time + 80 random bits). Pure except `new_ulid`."""
from __future__ import annotations

import os
import re
import time

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ULID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")


def ulid_from(t_ms: int, rand_bytes: bytes) -> str:
    """26-char ULID from a ms timestamp and at least 10 bytes (only the first 10 are used)."""
    t = int(t_ms)
    if not 0 <= t < (1 << 48):
        raise ValueError(f"ULID time out of range: {t_ms}")
    if len(rand_bytes) < 10:
        raise ValueError("ULID needs 10 random bytes")
    n = (t << 80) | int.from_bytes(rand_bytes[:10], "big")
    out = []
    for _ in range(26):
        out.append(ALPHABET[n & 31])
        n >>= 5
    return "".join(reversed(out))


def ulid_time_ms(u: str) -> int:
    n = 0
    for ch in u[:10].upper():
        n = (n << 5) | ALPHABET.index(ch)
    return n


def is_ulid(s: object) -> bool:
    return isinstance(s, str) and bool(ULID_RE.match(s))


def new_ulid(now_ms: int | None = None) -> str:
    return ulid_from(int(time.time() * 1000) if now_ms is None else now_ms, os.urandom(10))
