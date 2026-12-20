"""GET /v1/metrics body (docs/CONTRACTS.md §16). Pure: Drive items, Run items, the pack and the ML model in, one dict out.

Everything comes from what the store already holds (no workflow API call):
- drives / km / hours: Drive items (`DRIVE#<id>` / `META`). km = the item's `listing.km` (haversine path over the
  track's accepted fixes, written by the merge step; the route fills it once for older drives); a processed drive
  still without `listing` counts in `km_missing`.
  hours = (ended_at - started_at) per drive. Real and SIMULATED drives are counted apart; the headline is real only.
- pipeline runs: Run items (`RUN#<run_id>` / `META`) by their stored status.
- breakers mapped: the published pack's hazards with `t == "breaker"` that the Road map shows (build-time `st` not
  candidate/retired); `breakers_all` and `breakers_by_state` count every pack breaker.
- evaluation: the `evaluation` block of sba/params/ml_model.json (rule vs ML model, leave-one-drive-out).
"""
from __future__ import annotations

from . import drives as DV


def _blank():
    return {"drives": 0, "drives_processed": 0, "drives_failed": 0, "km": 0.0, "km_missing": 0, "hours": 0.0}


def compute(drive_items: list[dict], run_items: list[dict], pack: dict | None, model: dict | None) -> dict:
    groups = {"real": _blank(), "simulated": _blank()}
    for it in drive_items:
        s = DV.summary(it)
        g = groups["simulated" if s["simulated"] else "real"]
        g["drives"] += 1
        if s["status"] == "processed":
            g["drives_processed"] += 1
            if s["km"] is None:
                g["km_missing"] += 1
            else:
                g["km"] += float(s["km"])
        elif s["status"] == "failed":
            g["drives_failed"] += 1
        if s["minutes"] is not None and s["minutes"] > 0:
            g["hours"] += s["minutes"] / 60.0
    for g in groups.values():
        g["km"] = round(g["km"], 2)
        g["hours"] = round(g["hours"], 2)

    runs = {"succeeded": 0, "failed": 0, "running": 0, "other": 0, "total": 0}
    for r in run_items:
        st = str(r.get("status") or "").upper()
        k = {"SUCCEEDED": "succeeded", "FAILED": "failed", "TIMED_OUT": "failed", "ABORTED": "failed",
             "RUNNING": "running"}.get(st, "other")
        runs[k] += 1
        runs["total"] += 1

    hz = None
    if isinstance(pack, dict) and isinstance(pack.get("hazards"), list):
        hs = [h for h in pack["hazards"] if isinstance(h, dict)]
        br = [h for h in hs if h.get("t") == "breaker"]
        by_state: dict[str, int] = {}
        for h in br:
            by_state[str(h.get("st") or "unknown")] = by_state.get(str(h.get("st") or "unknown"), 0) + 1
        shown = [h for h in br if h.get("st") not in ("candidate", "retired")]  # what the Road map shows (build-time st)
        hz = {"breakers": len(shown), "breakers_all": len(br), "breakers_by_state": by_state, "hazards": len(hs),
              "pack_version": pack.get("version"), "provenance": pack.get("provenance"),
              "generated_at": pack.get("generated_at")}

    ev = None
    if isinstance(model, dict) and isinstance(model.get("evaluation"), dict):
        ev = {**model["evaluation"], "model_version": model.get("version"), "trained_on": model.get("trained_on"),
              "created": model.get("created")}
    return {"drives": groups["real"], "simulated_drives": groups["simulated"], "pipeline_runs": runs, "map": hz,
            "evaluation": ev,
            "sources": {"km": "sum of Drive listing.km (track path length) over processed drives",
                        "hours": "sum of ended_at - started_at over drives",
                        "pipeline_runs": "stored Run item statuses", "map": "published pack latest.json",
                        "evaluation": "sba/params/ml_model.json (results/ml-2026-12-20)"}}
