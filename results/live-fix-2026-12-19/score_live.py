"""Score live replays (before vs after the hf_frac fix) per speed band, and check live hf_frac against offline.

  python3 -I results/live-fix-2026-12-19/score_live.py <before_dir> <after_dir> > out.md

<dir>/<drive>.<vehicle>.json are written by web/src/lib/replay.test.ts (SBA_REPLAY_OUT). Bands: median GPS speed
(phone GPS, km/h) over tap/event time +-15 s: MAIN >= 20, MID 15-20, SLOW < 15. Matching as tools/label_match.py:
taps (breaker + pothole, time order) take one-to-one the unused event in [tap-4 s, tap+1.5 s] nearest to tap-1 s.
  - breaker taps called breaker: matched against the notable events only (what the phone pops), and the match is a
    breaker (notable is only ever a breaker today).
  - pops: notable events; "on no tap" = not matched to any tap by that same matching.
  - "same spot as offline RULE": an off-tap pop within 2 s of an offline detection with hit_len >= 1 and hf < 0.25.
"""
from __future__ import annotations

import bisect
import gzip
import json
import statistics
import sys
from pathlib import Path

DATA = Path("/Users/chaitanyakartik/Projects/speedbreaker-ahead/.sba-data/raw-store")
DRIVES = [("01MA718YETNJ2XJTDP5GCSD9MW", "car 17:03"), ("01MA4MR9ZJW8WVYA7GN37P348P", "bus (tuned on)"),
          ("01MA703T6NBNW06103XQEK87DT", "car 16:43")]
PRE, POST, AIM = 4000.0, 1500.0, 1000.0
BANDS = ["MAIN", "MID", "SLOW"]


def load(did):
    raw = DATA / "raw" / did
    drive = json.loads((raw / "drive.json").read_text())
    gps = []
    for f in sorted(raw.glob("chunk-*.json.gz")):
        g = json.loads(gzip.decompress(f.read_bytes())).get("gps") or {}
        for t, v in zip(g.get("t_recv_mono_ms") or [], g.get("speed_mps") or []):
            if v is not None and v >= 0:
                gps.append((t, v * 3.6))
    gps.sort()
    dets = json.loads((DATA / "derived" / did / "detections.json").read_text())
    pairs = drive["clock_pairs"]
    ms = [p[1] for p in pairs]

    def to_mono(t_epoch):  # nearest clock pair before (label_match.py mono_to_epoch, inverted)
        es = [p[0] for p in pairs]
        i = max(0, bisect.bisect_right(es, t_epoch) - 1)
        return pairs[i][1] + (t_epoch - pairs[i][0])
    for d in dets:
        d["t_mono"] = to_mono(d["t_ms"])
    gt = [g[0] for g in gps]

    def band(t):
        lo, hi = bisect.bisect_left(gt, t - 15000), bisect.bisect_right(gt, t + 15000)
        v = [g[1] for g in gps[lo:hi]]
        if not v:
            return "UNKNOWN"
        m = statistics.median(v)
        return "MAIN" if m >= 20 else "MID" if m >= 15 else "SLOW"
    taps = sorted([l for l in drive["passenger_labels"] if l["type"] in ("breaker", "pothole")], key=lambda l: l["t_mono_ms"])
    return drive, taps, dets, band, ms[0]


def match(taps, ts):
    used, out = set(), {}
    for i, tap in enumerate(taps):
        tt = tap["t_mono_ms"]
        c = [(abs(e - (tt - AIM)), j) for j, e in enumerate(ts) if j not in used and tt - PRE <= e <= tt + POST]
        if c:
            j = min(c)[1]
            used.add(j)
            out[i] = j
    return out


def score(evs, taps, dets, band):
    pops = [e for e in evs if e.get("notable")]
    m = match(taps, [e["t_mono_ms"] for e in pops])
    onb = {j for i, j in m.items()}
    off_rule = [d for d in dets if (d["features"].get("hit_len_m") or 0) >= 1.0 and d["features"].get("hf_frac") is not None
                and d["features"]["hf_frac"] < 0.25]
    res = {b: dict(btaps=0, called=0, pops=0, pops_breaker_tap=0, pops_pothole_tap=0, pops_no_tap=0, no_tap_offline_same=0)
           for b in BANDS + ["UNKNOWN", "ALL"]}
    for i, tap in enumerate(taps):
        if tap["type"] != "breaker":
            continue
        for b in (band(tap["t_mono_ms"]), "ALL"):
            res[b]["btaps"] += 1
            if i in m and pops[m[i]]["kind"] == "breaker":
                res[b]["called"] += 1
    inv = {j: i for i, j in m.items()}
    for j, e in enumerate(pops):
        for b in (band(e["t_mono_ms"]), "ALL"):
            r = res[b]
            r["pops"] += 1
            if j in inv:
                r["pops_breaker_tap" if taps[inv[j]]["type"] == "breaker" else "pops_pothole_tap"] += 1
            else:
                r["pops_no_tap"] += 1
                if any(abs(d["t_mono"] - e["t_mono_ms"]) <= 2000 for d in off_rule):
                    r["no_tap_offline_same"] += 1
    return res


def hf_agreement(evs, dets, band):
    """Live events vs the offline detection whose first trigger is within 0.5 s: |hf_live - hf_off|."""
    rows = []
    for e in evs:
        if e.get("hf_frac") is None:
            continue
        c = [d for d in dets if abs(d["t_mono"] - e["t_mono_ms"]) <= 500 and d["features"].get("hf_frac") is not None]
        if c:
            d = min(c, key=lambda d: abs(d["t_mono"] - e["t_mono_ms"]))
            rows.append((band(e["t_mono_ms"]), e["hf_frac"], d["features"]["hf_frac"]))
    return rows


def main():
    bdir, adir = Path(sys.argv[1]), Path(sys.argv[2])
    out = []
    summary = {}
    for did, name in DRIVES:
        drive, taps, dets, band, _ = load(did)
        for veh in ("car", "bus"):
            bf, af = bdir / f"{did}.{veh}.json", adir / f"{did}.{veh}.json"
            if not (bf.exists() and af.exists()):
                continue
            B, A = json.loads(bf.read_text())["evs"], json.loads(af.read_text())["evs"]
            sb, sa = score(B, taps, dets, band), score(A, taps, dets, band)
            summary[f"{did}.{veh}"] = {"before": sb, "after": sa}
            out.append(f"\n### {name} `{did}`, replayed as vehicle `{veh}`\n")
            out.append("| band | breaker taps | called breaker (pop) before | after | pops before | after | "
                       "pops on no tap before | after | of which offline RULE flags the same spot (after) | "
                       "pops on a pothole tap before | after |")
            out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
            for b in BANDS + ["ALL"]:
                x, y = sb[b], sa[b]
                out.append(f"| {b} | {x['btaps']} | {x['called']} | **{y['called']}** | {x['pops']} | {y['pops']} | "
                           f"{x['pops_no_tap']} | **{y['pops_no_tap']}** | {y['no_tap_offline_same']} | "
                           f"{x['pops_pothole_tap']} | {y['pops_pothole_tap']} |")
            if veh == "car":
                for lab, evs in (("before", B), ("after", A)):
                    rows = hf_agreement(evs, dets, band)
                    for bsel in ("MAIN", "ALL"):
                        r = [abs(a - o) for bb, a, o in rows if bsel == "ALL" or bb == bsel]
                        if r:
                            r.sort()
                            out.append(f"\nhf_frac live vs offline ({lab}, {bsel}, {len(r)} events paired within 0.5 s): "
                                       f"median |diff| {statistics.median(r):.3f}, 90th pct {r[int(0.9 * (len(r) - 1))]:.3f}, "
                                       f"max {r[-1]:.3f}")
    print("\n".join(out))
    (Path(sys.argv[2]) / "score_summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
