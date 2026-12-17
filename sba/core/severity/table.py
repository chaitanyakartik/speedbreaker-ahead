"""Tier 1 severity and advised speed: the table (SPEC §11.7). Pure.

Runs on the raw facts of passes (before the trust fold, SPEC §10.1): every crossing with a member detection (`detected`)
at a GPS speed in `severity.hit_speed_kmh` qualifies, repeat crossings within one drive included. The number may be
spoken only for a Confirmed breaker with >= `min_hits_for_number` qualifying hits; `advised_for` applies the state.
"""
from __future__ import annotations

import statistics


def grade_of(q: float, sv: dict) -> int:
    js = sv["J_star"]
    if q < sv["grade2_mult"] * js:
        return 1
    if q < sv["grade3_mult"] * js:
        return 2
    return 3


def qualifying(passes: list[dict], params: dict) -> list[float]:
    """q_i = J_i * (v_ref / v_i)^gamma for hits at v_i in the hit speed range. J = the detection's jolt_front."""
    sv = params["severity"]
    lo, hi = sv["hit_speed_kmh"]
    qs = []
    for p in sorted(passes, key=lambda p: (int(p["t_ms"]), p["drive_id"], int(p["crossing_seq"]))):
        if not p.get("detected"):
            continue
        v = p.get("speed_mps")
        j = p.get("jolt_front") if p.get("jolt_front") is not None else p.get("jolt")
        if v is None or j is None:
            continue
        v_kmh = v * 3.6
        if not (lo <= v_kmh <= hi):
            continue
        qs.append(float(j) * (sv["v_ref_kmh"] / v_kmh) ** sv["gamma"])
    return qs


def severity_table(hazard_class: str, passes: list[dict], params: dict) -> dict:
    """The stored severity block (advised speed before the state check: see `advised_for`)."""
    sv = params["severity"]
    qs = qualifying(passes, params)
    q = round(statistics.median(qs), 6) if qs else None
    grade = grade_of(q, sv) if q is not None else None
    advised, reason = None, None
    if hazard_class != "breaker":
        reason = "not_breaker"  # bump_unknown (and level-0 bump) never get a number
    elif len(qs) < sv["min_hits_for_number"]:
        reason = "too_few_hits"
    else:
        advised = sv["advised_by_grade"][str(grade)]
    return {"q_mps2": q, "gamma": sv["gamma"], "gamma_source": "default", "J_star": sv["J_star"], "grade": grade,
            "n_hits": len(qs), "advised_speed_kmh": advised, "method": "table", "reason": reason,
            "table_speed_kmh": advised}


def advised_for(severity: dict | None, state: str) -> tuple[int | None, str | None]:
    """(advised_speed_kmh, reason) given the hazard's current state: a number only when Confirmed."""
    if not severity:
        return None, "too_few_hits"
    v = severity.get("table_speed_kmh")
    if v is None:
        return None, severity.get("reason")
    if state != "confirmed":
        return None, "not_confirmed"
    return v, None
