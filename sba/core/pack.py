"""Build the hazard pack (SPEC §14.7 Tier 1 shape, CONTRACTS §5). Pure; `now_ms` is an argument."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json

from sba.core.severity.table import advised_for
from sba.core.trust.count import read_state


def iso_utc(ms: int) -> str:
    return _dt.datetime.fromtimestamp(ms / 1000.0, tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pack_hazard(hz: dict, now_ms: int, params: dict) -> dict | None:
    """One pack entry, or None if the hazard is retired (or not active) at `now_ms`."""
    if hz.get("status", "active") != "active":
        return None
    _, st = read_state(hz, now_ms, params)
    if st == "retired":
        return None
    sev = hz.get("severity") or {}
    v, _ = advised_for(sev, st)
    return {"id": hz["hazard_id"], "t": hz["class"], "lat": round(hz["lat"], 7), "lon": round(hz["lon"], 7),
            "hd": float(round(float(hz["heading_deg"]), 1)), "sev": sev.get("grade"), "v": v, "s": float(hz.get("s", 0.0)),
            "tl": hz.get("t_last") if hz.get("t_last") is not None else hz.get("last_seen"), "H": float(hz.get("half_life_d", params["trust"]["half_life_d"])),
            "ec": bool(hz.get("ever_confirmed")), "n": int(hz.get("n_hit") or 0), "st": st,
            "_prov": hz.get("provenance", "real")}


def build_pack(hazards: list[dict], params: dict, now_ms: int) -> dict:
    entries = [e for e in (pack_hazard(h, now_ms, params) for h in hazards) if e is not None]
    entries.sort(key=lambda e: e["id"])
    simulated = any(e["_prov"] == "SIMULATED" for e in entries)
    for e in entries:
        e.pop("_prov")
    body = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    gen = iso_utc(now_ms)
    t = params["trust"]
    return {"schema": "sba.pack/1", "version": f"{gen}-{hashlib.sha256(body).hexdigest()[:8]}",
            "params_version": params.get("params_version"), "generated_at": gen,
            "provenance": "SIMULATED" if simulated else "real",
            "thresholds": {"speak": t["speak"], "chime": t["chime"]},
            "hazards": entries, "coverage": []}
