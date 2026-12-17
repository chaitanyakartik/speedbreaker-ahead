"""The per-hazard fold (SPEC §10.1 order: match -> severity -> trust; §10.4 derived, never accumulated). Pure."""
from __future__ import annotations

from sba.core.severity.table import advised_for, severity_table
from sba.core.trust.count import fold_count

HAZARD_DERIVED = ("s", "t_last", "half_life_d", "state", "ever_confirmed", "n_hit", "n_clean", "n_neutral",
                  "severity", "params_version")


def finalize(hazard: dict, passes: list[dict], params: dict) -> tuple[dict, list[dict]]:
    """Severity on the raw facts, then the count fold. Returns new (hazard, passes) dicts; inputs untouched.

    The stored `state` is the state at t_last; decay to `now` happens only at read and publish time.
    """
    hz = dict(hazard)
    sev = severity_table(hz["class"], passes, params)
    results, final = fold_count(passes, params)
    by_key = {r["key"]: r for r in results}
    new_passes = []
    for p in passes:
        r = by_key[(p["drive_id"], int(p["crossing_seq"]))]
        q = dict(p)
        q.update(outcome=r["outcome"], s_before=r["s_before"], s_after=r["s_after"])
        new_passes.append(q)
    hz.update({k: final[k] for k in ("s", "t_last", "half_life_d", "state", "ever_confirmed", "n_hit", "n_clean",
                                     "n_neutral")})
    if hz["t_last"] is None:
        hz["half_life_d"] = params["trust"]["half_life_d"]
    v, reason = advised_for(sev, final["state"])
    sev["advised_speed_kmh"] = v
    sev["reason"] = reason
    hz["severity"] = sev
    hz["params_version"] = params.get("params_version")
    new_passes.sort(key=lambda p: (p["drive_id"], int(p["crossing_seq"])))
    return hz, new_passes
