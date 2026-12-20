"""Drive check 2026-12-19 scorer (see SPEC.md in this folder). Measures only; changes no threshold.

  python3 -I score.py            # fetch the 3 drives (token from TOKEN_FILE), save raw-<id>.json, print + write tables
  python3 -I score.py --offline  # re-score from the saved raw-<id>.json files

Matching follows tools/label_match.py: taps (breaker + pothole, in time order) take one-to-one the unused event inside
[tap-4.0 s, tap+1.5 s] nearest to tap-1.0 s.
  - "taps with any event": taps matched against ALL events of that stream.
  - "caught by X": taps matched against only the events that pass X (RULE offline / RULE live / notable live / class=breaker).
    The same matching assigns each flagged event to a breaker tap, a pothole tap, or no tap (the false-flag split).
"""
from __future__ import annotations

import json
import math
import os
import statistics
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "https://main.d1ffa2n9l81sv7.amplifyapp.com"
TOKEN_FILE = os.environ.get("SBA_TOKEN_FILE", "/private/tmp/claude-501/s/221624622069/scratchpad/tok")
DRIVES = [
    ("01MA703T6NBNW06103XQEK87DT", "car 16:43 (new)"),
    ("01MA718YETNJ2XJTDP5GCSD9MW", "car 17:03 (new)"),
    ("01MA4MR9ZJW8WVYA7GN37P348P", "bus (tuned on, reference)"),
]
PRE, POST, AIM = 4.0, 1.5, 1.0
LEN_MIN, HF_MAX = 1.0, 0.25
BANDS = ["MAIN", "MID", "SLOW", "UNKNOWN"]
GAP_S = 10.0  # track intervals longer than this count as UNKNOWN time, no distance


def fetch(did: str) -> dict:
    tok = Path(TOKEN_FILE).read_text().strip()
    req = urllib.request.Request(f"{BASE}/v1/drives/{did}", headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
    (HERE / f"raw-{did}.json").write_bytes(body)
    return json.loads(body)


def speed_ctx(track, t):
    v = [p[3] for p in track if p[3] is not None and t - 15 <= p[0] <= t + 15]
    return statistics.median(v) if v else None


def band(v):
    if v is None:
        return "UNKNOWN"
    return "MAIN" if v >= 20 else "MID" if v >= 15 else "SLOW"


def hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[1], a[2], b[1], b[2]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def match(taps, evs):
    """taps: list of t; evs: list of t. Returns {tap_i: ev_j}."""
    used, out = set(), {}
    for i, t in enumerate(taps):
        c = [(abs(e - (t - AIM)), j) for j, e in enumerate(evs) if j not in used and t - PRE <= e <= t + POST]
        if c:
            j = min(c)[1]
            used.add(j)
            out[i] = j
    return out


def rule(e, live):
    L, hf = e.get("hit_len_m"), e.get("hf_frac")
    if L is None or L < LEN_MIN:
        return False
    if hf is None:
        return live
    return hf < HF_MAX


def band_time(track):
    mins = {b: 0.0 for b in BANDS}
    km = {b: 0.0 for b in BANDS}
    pts = [p for p in track if p[0] >= 0]
    for a, b in zip(pts, pts[1:]):
        dt = b[0] - a[0]
        if dt <= 0:
            continue
        if dt > GAP_S:
            mins["UNKNOWN"] += dt / 60
            continue
        bd = band(speed_ctx(track, (a[0] + b[0]) / 2))
        mins[bd] += dt / 60
        if None not in (a[1], a[2], b[1], b[2]):
            km[bd] += hav(a, b)
    return mins, km


def score(d):
    tr = d["track"]
    taps = sorted([l for l in d["labels"] if l["type"] in ("breaker", "pothole")], key=lambda l: l["t_s"])
    tt = [l["t_s"] for l in taps]
    for l in taps:
        l["v"] = speed_ctx(tr, l["t_s"])
        l["band"] = band(l["v"])
    off, live = d["detections"], d["live_events"]
    for e in off + live:
        e["v"] = speed_ctx(tr, e["t_s"])
        e["band"] = band(e["v"])
    streams = {
        "off_any": off,
        "off_rule": [e for e in off if rule(e, False)],
        "off_cls": [e for e in off if e["class"] == "breaker"],
        "live_any": live,
        "live_rule": [e for e in live if rule(e, True)],
        "live_notable": [e for e in live if e.get("notable")],
        "live_kind": [e for e in live if e.get("kind") == "breaker"],
    }
    res = {}
    for k, evs in streams.items():
        m = match(tt, [e["t_s"] for e in evs])
        on = {j: taps[i]["type"] for i, j in m.items()}
        caught = {i for i in m}
        rows = {}
        for b in BANDS + ["ALL"]:
            inb = lambda x: b == "ALL" or x["band"] == b  # noqa: E731
            bt = [i for i, l in enumerate(taps) if l["type"] == "breaker" and inb(l)]
            fl = [j for j, e in enumerate(evs) if inb(e)]
            rows[b] = {
                "breaker_taps": len(bt),
                "caught": sum(i in caught for i in bt),
                "flags": len(fl),
                "on_breaker": sum(on.get(j) == "breaker" for j in fl),
                "on_pothole": sum(on.get(j) == "pothole" for j in fl),
                "on_none": sum(j not in on for j in fl),
            }
        res[k] = {"rows": rows, "on": on, "evs": evs}
    mins, km = band_time(tr)
    return taps, res, mins, km


def main():
    offline = "--offline" in sys.argv
    out, summary = [], {}
    out.append("<!-- generated by score.py -->")
    for did, name in DRIVES:
        d = json.loads((HERE / f"raw-{did}.json").read_text()) if offline else fetch(did)
        dv = d["drive"]
        taps, res, mins, km = score(d)
        nb = sum(l["type"] == "breaker" for l in taps)
        out.append(f"\n## {name}: `{did}`\n")
        out.append(f"{dv.get('vehicle')}/{dv.get('mount')}, {dv.get('minutes')} min, {dv.get('km')} km (API); "
                   f"{nb} breaker taps, {len(taps) - nb} pothole taps, {len(d['detections'])} offline detections, "
                   f"{len(d['live_events'])} live events.\n")
        out.append("### Time and distance per band (track, 30 s median speed context)\n")
        out.append("| band | minutes | km |\n|---|---:|---:|")
        for b in BANDS:
            out.append(f"| {b} | {mins[b]:.1f} | {km[b]:.2f} |")
        out.append("\n### Breaker taps and flags per band\n")
        out.append("| band | breaker taps | with any offline event | caught RULE offline | caught class=breaker | "
                   "with any live event | caught RULE live | caught notable live | RULE offline flags | "
                   "false: on pothole tap | false: on no tap | RULE live flags | false: on pothole | false: on no tap |")
        out.append("|---|" + "---:|" * 13)
        for b in BANDS + ["ALL"]:
            r = {k: v["rows"][b] for k, v in res.items()}
            o, lv = r["off_rule"], r["live_rule"]
            out.append(f"| {b} | {o['breaker_taps']} | {r['off_any']['caught']} | {o['caught']} | {r['off_cls']['caught']} | "
                       f"{r['live_any']['caught']} | {lv['caught']} | {r['live_notable']['caught']} | {o['flags']} | "
                       f"{o['on_pothole']} | {o['on_none']} | {lv['flags']} | {lv['on_pothole']} | {lv['on_none']} |")
        out.append("\nOther flag sets, ALL bands (flags / on breaker / on pothole / on no tap): "
                   + "; ".join(f"{k} {res[k]['rows']['ALL']['flags']}/{res[k]['rows']['ALL']['on_breaker']}/"
                               f"{res[k]['rows']['ALL']['on_pothole']}/{res[k]['rows']['ALL']['on_none']}"
                               for k in ("off_cls", "live_notable", "live_kind")))
        out.append("\n### Breaker taps, one by one\n")
        out.append("| t_s | band | km/h | lat | lon | offline RULE event (len, hf, peak) | live RULE | notable |")
        out.append("|---:|---|---:|---:|---:|---|---|---|")
        tt = [l["t_s"] for l in taps]
        mm = {k: match(tt, [e["t_s"] for e in res[k]["evs"]]) for k in ("off_any", "off_rule", "live_rule", "live_notable")}
        for i, l in enumerate(taps):
            if l["type"] != "breaker":
                continue
            ea = res["off_any"]["evs"][mm["off_any"][i]] if i in mm["off_any"] else None
            desc = ("yes" if i in mm["off_rule"] else "no") + (
                f" (nearest any: {ea['class']}, {ea['hit_len_m']}, {ea['hf_frac']}, {ea['jolt_peak']})" if ea else " (no event)")
            v = f"{l['v']:.0f}" if l["v"] is not None else "?"
            out.append(f"| {l['t_s']:.1f} | {l['band']} | {v} | {l['lat']} | {l['lon']} | {desc} | "
                       f"{'yes' if i in mm['live_rule'] else 'no'} | {'yes' if i in mm['live_notable'] else 'no'} |")
        out.append("\n### RULE-flagged offline detections NOT on a breaker tap (candidates for the missed breaker)\n")
        out.append("| t_s | lat | lon | band | km/h | hit_len_m | hf_frac | jolt_peak | class | on |")
        out.append("|---:|---:|---:|---|---:|---:|---:|---:|---|---|")
        ro = res["off_rule"]
        nf = 0
        for j, e in enumerate(ro["evs"]):
            if ro["on"].get(j) == "breaker":
                continue
            nf += 1
            v = f"{e['v']:.0f}" if e["v"] is not None else "?"
            out.append(f"| {e['t_s']:.1f} | {e['lat']} | {e['lon']} | {e['band']} | {v} | {e['hit_len_m']} | {e['hf_frac']} | "
                       f"{e['jolt_peak']} | {e['class']} | {ro['on'].get(j, 'no tap')} |")
        if not nf:
            out.append("| (none) |||||||||| ")
        summary[did] = {"name": name, "MAIN": {k: res[k]["rows"]["MAIN"] for k in res}, "ALL": {k: res[k]["rows"]["ALL"] for k in res},
                        "mins": mins, "km": km}
    (HERE / "tables.md").write_text("\n".join(out) + "\n")
    (HERE / "summary.json").write_text(json.dumps(summary, indent=1))
    print("\n".join(out))


if __name__ == "__main__":
    main()
