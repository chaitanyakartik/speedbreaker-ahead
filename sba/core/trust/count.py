"""Tier 1 trust: a pass count with time decay (SPEC §10.8). Pure; `now` is always an argument.

The log-odds rule (Tier 2, F4b) replaces `fold_count` later; the pass records and the fold order stay.
"""
from __future__ import annotations

DAY_MS = 86_400_000.0
STATE_RANK = {"retired": 0, "candidate": 1, "unconfirmed": 2, "fading": 2, "confirmed": 3}


def decay(s: float, dt_ms: float, half_life_d: float) -> float:
    """A positive score decays toward 0; a score at or below 0 never decays (so a retired hazard stays retired)."""
    if s <= 0.0 or dt_ms <= 0.0:
        return s
    return s * 2.0 ** (-(dt_ms / DAY_MS) / half_life_d)


def state_of(s: float, ever_confirmed: bool, n_clean: int, t: dict) -> str:
    """t = params["trust"]."""
    if s <= t["retire_s"] and n_clean >= t["retire_min_clean"]:
        return "retired"
    if s >= t["speak"]:
        return "confirmed"
    if s >= t["chime"]:
        return "fading" if ever_confirmed else "unconfirmed"
    return "candidate"


def raw_outcome(p: dict, params: dict) -> str:
    """Outcome from the raw facts alone (before the one-vote-per-drive rule)."""
    if p.get("detected"):
        return "hit"
    pp = params["passes"]
    v = p.get("speed_mps")
    acc = p.get("gps_acc_m")
    if v is not None and v * 3.6 >= pp["clean_min_kmh"] and acc is not None and acc <= pp["clean_max_gps_acc_m"]:
        return "clean"
    return "neutral"


def fold_order(p: dict):
    return (int(p["t_ms"]), p["drive_id"], int(p["crossing_seq"]))


def fold_count(passes: list[dict], params: dict, half_life_d: float | None = None) -> tuple[list[dict], dict]:
    """Fold passes in (time, drive_id, crossing_seq) order. Returns (per-pass results in that order, final).

    Per pass: {"key", "outcome", "s_before", "s_after", "votes"}. Final: {"s", "t_last", "ever_confirmed", "n_hit",
    "n_clean", "n_neutral", "state"} where state is at t_last (read-time decay is `read_state`).
    One vote per drive: only the drive's first crossing (in fold order) can be hit/clean; later ones are neutral, even
    when the first crossing itself was neutral.
    """
    t = params["trust"]
    H = float(half_life_d if half_life_d is not None else t["half_life_d"])
    s, t_last, ec = 0.0, None, False
    n_hit = n_clean = n_neutral = 0
    voted: set[str] = set()
    out = []
    for p in sorted(passes, key=fold_order):
        tp = int(p["t_ms"])
        if t_last is not None:
            s = decay(s, tp - t_last, H)
        s_before = s
        first = p["drive_id"] not in voted
        voted.add(p["drive_id"])
        oc = raw_outcome(p, params) if first else "neutral"
        if oc == "hit":
            s = min(s + 1.0, float(t["s_max"]))
            n_hit += 1
        elif oc == "clean":
            s = max(s - 1.0, float(t["s_min"]))
            n_clean += 1
        else:
            n_neutral += 1
        t_last = tp
        if s >= t["speak"]:
            ec = True
        out.append({"key": (p["drive_id"], int(p["crossing_seq"])), "outcome": oc, "votes": first,
                    "s_before": round(s_before, 9), "s_after": round(s, 9)})
    final = {"s": round(s, 9), "t_last": t_last, "half_life_d": H, "ever_confirmed": ec, "n_hit": n_hit,
             "n_clean": n_clean, "n_neutral": n_neutral,
             "state": state_of(s, ec, n_clean, t)}
    return out, final


def read_s(hazard: dict, now_ms: int) -> float:
    """The hazard's s decayed from t_last to now (the same formula the phone runs offline)."""
    s = float(hazard.get("s") or 0.0)
    tl = hazard.get("t_last")
    if tl is None:
        return s
    return decay(s, now_ms - int(tl), float(hazard.get("half_life_d") or 120))


def read_state(hazard: dict, now_ms: int, params: dict) -> tuple[float, str]:
    s = read_s(hazard, now_ms)
    return s, state_of(s, bool(hazard.get("ever_confirmed")), int(hazard.get("n_clean") or 0), params["trust"])
