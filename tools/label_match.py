"""Match a real drive's passenger labels (breaker / pothole taps, road_good / road_bad stretches) against the offline
detections and the phone's live events. Read-only; prints a report.

  uv run python tools/label_match.py <drive_id> [--pre 4] [--post 1.5]

A tap is made AFTER the jolt is felt, so a detection matches a tap when det_t is in [tap - pre, tap + post] seconds.
Clusters of taps (several potholes in a row) are matched one-to-one, greedily by time order.
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import os
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    return ROOT / os.environ.get("SBA_DATA_DIR", ".sba-data")


def mono_to_epoch(pairs: list, t_mono: float) -> float:
    """Nearest clock pair (epoch_ms, mono_ms) before t (or the first)."""
    ms = [p[1] for p in pairs]
    i = max(0, bisect.bisect_right(ms, t_mono) - 1)
    e, m = pairs[i]
    return e + (t_mono - m)


def load(drive_id: str):
    raw = data_dir() / "raw-store" / "raw" / drive_id
    der = data_dir() / "raw-store" / "derived" / drive_id
    drive = json.loads((raw / "drive.json").read_text())
    dets = json.loads((der / "detections.json").read_text())
    gps = []
    for f in sorted(raw.glob("chunk-*.json.gz")):
        c = json.loads(gzip.open(f).read())
        g = c["gps"]
        for t, v in zip(g["t_epoch_ms"], g["speed_mps"]):
            if v is not None:
                gps.append((t, v * 3.6))
    gps.sort()
    return drive, dets, gps


def speed_at(gps: list, t_epoch: float) -> float | None:
    if not gps:
        return None
    ts = [g[0] for g in gps]
    i = bisect.bisect_left(ts, t_epoch)
    best = min((j for j in (i - 1, i) if 0 <= j < len(gps)), key=lambda j: abs(gps[j][0] - t_epoch))
    return gps[best][1] if abs(gps[best][0] - t_epoch) < 5000 else None


def match(taps: list[float], evs: list[float], pre_ms: float, post_ms: float) -> dict[int, int]:
    """Greedy one-to-one: each tap (in time order) takes the strongest-unused... here simply the nearest-in-time unused
    event inside its window. Returns {tap_index: event_index}."""
    used: set[int] = set()
    out = {}
    for i, t in enumerate(taps):
        cands = [(abs(e - (t - 1000)), j) for j, e in enumerate(evs) if j not in used and t - pre_ms <= e <= t + post_ms]
        if cands:
            _, j = min(cands)
            used.add(j)
            out[i] = j
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("drive_id")
    ap.add_argument("--pre", type=float, default=4.0)
    ap.add_argument("--post", type=float, default=1.5)
    a = ap.parse_args()
    drive, dets, gps = load(a.drive_id)
    pairs = drive["clock_pairs"]
    t0 = drive["started_at"]
    labels = [dict(l, t=mono_to_epoch(pairs, l["t_mono_ms"])) for l in drive["passenger_labels"]]
    taps = [l for l in labels if l["type"] in ("breaker", "pothole")]
    live = [dict(e, t=mono_to_epoch(pairs, e["t_mono_ms"])) for e in drive["client_log"] if e["type"] == "live_event"]
    rel = lambda t: (t - t0) / 1000  # noqa: E731

    # road stretches (driving time, for rates)
    stretches, cur = [], None
    for l in labels:
        if l["type"] in ("road_good", "road_bad", "road_end"):
            if cur:
                stretches.append((cur[0], cur[1], l["t"]))
            cur = (l["type"], l["t"]) if l["type"] != "road_end" else None
    if cur:
        stretches.append((cur[0], cur[1], drive.get("ended_at") or cur[1]))

    pre, post = a.pre * 1000, a.post * 1000
    print(f"drive {a.drive_id}: {round((drive['ended_at'] - t0) / 60000, 1)} min, mount {drive['mount']}, "
          f"{len(taps)} taps ({sum(l['type'] == 'breaker' for l in taps)} breaker, {sum(l['type'] == 'pothole' for l in taps)} pothole), "
          f"{len(dets)} offline detections, {len(live)} live events; window [tap-{a.pre}s, tap+{a.post}s]")
    for s in stretches:
        print(f"  stretch {s[0]} {rel(s[1]):.0f}-{rel(s[2]):.0f} s")

    for name, evs, tkey in (("OFFLINE", dets, "t_ms"), ("LIVE", live, "t")):
        et = [e[tkey] for e in evs]
        m = match([l["t"] for l in taps], et, pre, post)
        print(f"\n== {name}: {len(m)}/{len(taps)} taps matched; {len(evs) - len(m)} of {len(evs)} events unmatched")
        for i, l in enumerate(taps):
            v = speed_at(gps, l["t"])
            if i in m:
                e = evs[m[i]]
                if name == "OFFLINE":
                    f = e["features"]
                    desc = f"{e['class']:<12} peak {f['jolt_peak']:.2f} front {f['jolt_front']:.2f} len {f['hit_len_m']:.2f} m hf {f['hf_frac']} σbg {f['sigma_bg']} dt {(e['t_ms'] - l['t']) / 1000:+.1f}s"
                else:
                    desc = f"{e['kind']:<9} g{e['grade']} peak {e['jolt_peak']:.2f} thr {e['threshold']:.2f} dt {(e['t'] - l['t']) / 1000:+.1f}s"
            else:
                desc = "-- MISSED --"
            print(f"  {rel(l['t']):6.0f}s {l['type']:<8} {('%.0f' % v) if v is not None else '?':>3} km/h  {desc}")
        un = [e for j, e in enumerate(evs) if j not in set(m.values())]
        if name == "OFFLINE":
            pk_m = [evs[j]["features"]["jolt_peak"] for j in m.values()]
            pk_u = [e["features"]["jolt_peak"] for e in un]
            cls_u = {}
            for e in un:
                cls_u[e["class"]] = cls_u.get(e["class"], 0) + 1
            print(f"  unmatched by class: {cls_u}")
        else:
            pk_m = [evs[j]["jolt_peak"] for j in m.values()]
            pk_u = [e["jolt_peak"] for e in un]
        if pk_m and pk_u:
            print(f"  jolt_peak median: matched {statistics.median(pk_m):.2f}  unmatched {statistics.median(pk_u):.2f}; "
                  f"unmatched above the weakest matched: {sum(p >= min(pk_m) for p in pk_u)}")
        sp_u = [speed_at(gps, e[tkey]) for e in un]
        sp_u = [s for s in sp_u if s is not None]
        if sp_u:
            print(f"  unmatched at <15 km/h: {sum(s < 15 for s in sp_u)}/{len(sp_u)}")


if __name__ == "__main__":
    main()
