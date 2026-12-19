"""Independent checker for SPEC.md (drive check 2026-12-19). Stdlib only.

  python3 -I check.py [--fetch]

Reads raw-check-<id>.json (the live API response, saved here; --fetch re-pulls with the token in the scratchpad) and
writes CHECK.json.

Choices the spec leaves open (stated so a disagreement with score.py can be traced):
- "Caught by X": the events passing filter X (RULE offline, RULE live, notable live) are matched one-to-one against ALL
  taps (breaker + pothole) in tap time order, each tap taking the unused event nearest to tap_t - 1.0 s inside
  [tap - 4.0, tap + 1.5] (tools/label_match.py). A breaker tap is caught if it got an event. A flag is "false" when it is
  not matched to a breaker tap; split into matched-to-a-pothole-tap and matched-to-no-tap.
  "Taps with any event" = the same matching against all events of that source (offline / live).
- RULE: hit_len_m >= 1.0 and hf_frac < 0.25; hf_frac null -> length test only; hit_len_m null -> not flagged.
- Band of a tap/flag: median non-null track speed over [t-15, t+15]; no samples -> UNKNOWN. MAIN >=20, MID [15,20), SLOW <15.
- Minutes/km per band: each track interval (i -> i+1) with dt <= 10 s is given point i's band; km by haversine.
  Intervals longer than 10 s (gaps) are left out.
"""
from __future__ import annotations

import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVES = {
    "01MA703T6NBNW06103XQEK87DT": "car 16:43",
    "01MA718YETNJ2XJTDP5GCSD9MW": "car 17:03",
    "01MA4MR9ZJW8WVYA7GN37P348P": "bus (tuning drive)",
}
BASE = "https://main.d1ffa2n9l81sv7.amplifyapp.com"
TOK = "/private/tmp/claude-501/s/221624622069/scratchpad/tok"
BANDS = ("MAIN", "MID", "SLOW", "UNKNOWN")
PRE, POST = 4.0, 1.5


def fetch(did: str) -> None:
    tok = Path(TOK).read_text().strip()
    subprocess.run(["curl", "-sf", "-H", f"Authorization: Bearer {tok}", f"{BASE}/v1/drives/{did}",
                    "-o", str(HERE / f"raw-check-{did}.json")], check=True)


def rule(e: dict) -> bool:
    hl, hf = e.get("hit_len_m"), e.get("hf_frac")
    if hl is None or hl < 1.0:
        return False
    return hf is None or hf < 0.25


def ctx_speed(track: list, t: float):
    v = [p[3] for p in track if p[3] is not None and t - 15 <= p[0] <= t + 15]
    return statistics.median(v) if v else None


def band(s) -> str:
    if s is None:
        return "UNKNOWN"
    return "MAIN" if s >= 20 else "MID" if s >= 15 else "SLOW"


def match(taps: list, evs: list) -> dict:
    """{tap_index: event_index}; taps and evs are lists of t_s, taps in time order."""
    used, out = set(), {}
    for i, t in enumerate(taps):
        c = [(abs(e - (t - 1.0)), j) for j, e in enumerate(evs) if j not in used and t - PRE <= e <= t + POST]
        if c:
            _, j = min(c)
            used.add(j)
            out[i] = j
    return out


def hav_km(a, b) -> float:
    if None in (a[1], a[2], b[1], b[2]):
        return 0.0
    la1, lo1, la2, lo2 = map(math.radians, (a[1], a[2], b[1], b[2]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def score(did: str) -> dict:
    d = json.loads((HERE / f"raw-check-{did}.json").read_text())
    track = sorted(d["track"], key=lambda p: p[0])
    taps = sorted([l for l in d["labels"] if l["type"] in ("breaker", "pothole")], key=lambda l: l["t_s"])
    tap_t = [l["t_s"] for l in taps]
    for l in taps:
        l["speed"] = ctx_speed(track, l["t_s"])
        l["band"] = band(l["speed"])
    dets, live = d["detections"], d["live_events"]
    for e in dets + live:
        e["speed"] = ctx_speed(track, e["t_s"])
        e["band"] = band(e["speed"])

    def run(evs):
        m = match(tap_t, [e["t_s"] for e in evs])
        return m, {j: i for i, j in m.items()}

    sources = {
        "any_offline": dets,
        "any_live": live,
        "rule_offline": [e for e in dets if rule(e)],
        "rule_live": [e for e in live if rule(e)],
        "class_breaker_offline": [e for e in dets if e.get("class") == "breaker"],
        "notable": [e for e in live if e.get("notable") is True],
    }
    res = {k: run(v) for k, v in sources.items()}

    out = {b: {} for b in BANDS + ("ALL",)}
    for b in out:
        inb = (lambda x: True) if b == "ALL" else (lambda x, b=b: x["band"] == b)
        bt = [i for i, l in enumerate(taps) if l["type"] == "breaker" and inb(l)]
        r = out[b]
        r["breaker_taps"] = len(bt)
        r["pothole_taps"] = sum(1 for l in taps if l["type"] == "pothole" and inb(l))
        r["taps_with_any_offline_event"] = sum(i in res["any_offline"][0] for i in bt)
        r["taps_with_any_live_event"] = sum(i in res["any_live"][0] for i in bt)
        r["taps_with_any_event"] = sum(i in res["any_offline"][0] or i in res["any_live"][0] for i in bt)
        r["taps_caught_rule_offline"] = sum(i in res["rule_offline"][0] for i in bt)
        r["taps_caught_rule_live"] = sum(i in res["rule_live"][0] for i in bt)
        r["taps_caught_class_breaker_offline"] = sum(i in res["class_breaker_offline"][0] for i in bt)
        r["taps_caught_notable"] = sum(i in res["notable"][0] for i in bt)
        for key, name in (("rule_offline", "rule_offline"), ("rule_live", "rule_live"),
                          ("class_breaker_offline", "class_breaker_offline"), ("notable", "notable")):
            evs, inv = sources[key], res[key][1]
            fl = [j for j, e in enumerate(evs) if inb(e)]
            on_b = [j for j in fl if j in inv and taps[inv[j]]["type"] == "breaker"]
            on_p = [j for j in fl if j in inv and taps[inv[j]]["type"] == "pothole"]
            pre = "rule_" if name.startswith("rule") else ""
            stem = name if name.startswith("rule") else name
            r[f"{stem.replace('rule_', 'rule_flags_')}" if pre else f"{stem}_flags"] = len(fl)
            fk = stem.replace("rule_", "rule_false_") if pre else f"{stem}_false"
            r[fk] = len(fl) - len(on_b)
            r[fk + "_on_pothole_tap"] = len(on_p)
            r[fk + "_on_no_tap"] = len(fl) - len(on_b) - len(on_p)

    # minutes / km per band
    mins = {b: 0.0 for b in BANDS}
    km = {b: 0.0 for b in BANDS}
    for a, c in zip(track, track[1:]):
        dt = c[0] - a[0]
        if dt <= 0 or dt > 10:
            continue
        b = band(ctx_speed(track, a[0]))
        mins[b] += dt / 60
        km[b] += hav_km(a, c)
    for b in BANDS:
        out[b]["minutes"] = round(mins[b], 2)
        out[b]["km"] = round(km[b], 3)
    out["ALL"]["minutes"] = round(sum(mins.values()), 2)
    out["ALL"]["km"] = round(sum(km.values()), 3)

    inv = res["rule_offline"][1]
    false_list = []
    for j, e in enumerate(sources["rule_offline"]):
        if j in inv and taps[inv[j]]["type"] == "breaker":
            continue
        false_list.append({"t_s": e["t_s"], "lat": e["lat"], "lon": e["lon"], "band": e["band"],
                           "speed_kmh": None if e["speed"] is None else round(e["speed"], 1),
                           "hit_len_m": e["hit_len_m"], "hf_frac": e["hf_frac"], "jolt_peak": e["jolt_peak"],
                           "class": e.get("class"),
                           "on": taps[inv[j]]["type"] + f"_tap@{taps[inv[j]]['t_s']}" if j in inv else "no_tap"})
    tap_list = []
    for i, l in enumerate(taps):
        if l["type"] != "breaker":
            continue
        tap_list.append({"t_s": l["t_s"], "lat": l["lat"], "lon": l["lon"], "band": l["band"],
                         "speed_kmh": None if l["speed"] is None else round(l["speed"], 1),
                         **{f"caught_{k}": i in res[k][0] for k in res}})
    return {"label": DRIVES[did], "bands": out, "rule_false_offline_list": false_list, "breaker_tap_list": tap_list}


def main():
    if "--fetch" in sys.argv:
        for did in DRIVES:
            fetch(did)
    result = {"spec": "SPEC.md", "method": __doc__.strip(), "drives": {did: score(did) for did in DRIVES}}
    (HERE / "CHECK.json").write_text(json.dumps(result, indent=1))
    for did, r in result["drives"].items():
        m = r["bands"]["MAIN"]
        print(did, r["label"], json.dumps(m))


if __name__ == "__main__":
    main()
