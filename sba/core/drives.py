"""Drive summaries and the drive-detail view (docs/CONTRACTS.md §14). Pure: dicts in, dicts out.

Used by the API (`GET /v1/drives`, `GET /v1/drives/{id}`) and by the pipeline's merge step (which caches the parts
that need the derived files, `listing` = {km, n_detections}, on the Drive item so the list never reads S3 per drive).
"""
from __future__ import annotations

import bisect
import math
from decimal import Decimal

STAGES = ("survey", "map", "warn")
LABEL_TYPES = ("breaker", "pothole", "road_good", "road_bad")
DET_CLASSES = ("breaker", "bump_unknown", "rough_stretch", "rumble", "bump")
STATUS_MAP = {"uploading": "uploading", "uploaded": "uploaded", "processing": "processing", "done": "processed",
              "processed": "processed", "failed": "failed"}
MAX_TRACK_POINTS = 2000
FILL_WINDOW_MS = 3000  # a label / live event without lat/lon takes the nearest GPS fix within 3 s (contract §14)
EARTH_R_M = 6371008.8  # mean Earth radius (IUGG)


def clean(v):
    """Plain JSON: Decimal -> int/float, non-finite floats -> None, tuples -> lists."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if isinstance(v, Decimal):
        v = int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _num(v):
    v = clean(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v


# Growing per-drive arrays stay in raw drive.json only (S3 / the raw store), never on the Drive item: a long drive's
# client_log would pass DynamoDB's 400 KB item limit. The item keeps their counts under `counts` instead.
ITEM_DROP = ("passenger_labels", "client_log", "live_events", "clock_pairs")


def label_counts(d: dict) -> dict:
    out = {t: 0 for t in LABEL_TYPES}
    for lb in d.get("passenger_labels") or []:
        if isinstance(lb, dict) and lb.get("type") in out:
            out[lb["type"]] += 1
    return out


def item_fields(rec: dict) -> dict:
    """drive.json -> the fields stored on the Drive item: everything but ITEM_DROP, plus `counts`."""
    out = {k: v for k, v in rec.items() if k not in ITEM_DROP}
    out["counts"] = {"n_labels": label_counts(rec), "n_live_events": len(live_event_entries(rec)),
                     "has_labels": bool(rec.get("passenger_labels"))}
    return out


def _counts(d: dict) -> dict | None:
    c = d.get("counts")
    return c if isinstance(c, dict) and d.get("passenger_labels") is None and d.get("client_log") is None else None


def stage_of(d: dict) -> str:
    s = d.get("stage")
    if s in STAGES:
        return s
    c = _counts(d)
    if c is not None:
        return "survey" if c.get("has_labels") else "map"
    return "survey" if d.get("passenger_labels") else "map"


def device_name_of(d: dict):
    n = d.get("device_name")
    return n.strip() or None if isinstance(n, str) else None


def live_event_entries(d: dict) -> list[dict]:
    """Live events stored with the drive: `live_events` when the phone writes that list, else the recorder's
    `client_log` entries of type `live_event` (the LiveEvent spread over the log entry, so its own t_mono_ms wins)."""
    le = d.get("live_events")
    if isinstance(le, list):
        return [e for e in le if isinstance(e, dict)]
    return [e for e in (d.get("client_log") or []) if isinstance(e, dict) and e.get("type") == "live_event"]


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R_M * math.asin(min(1.0, math.sqrt(a)))


def km_of_fixes(fixes: list) -> float | None:
    """Path length over the accepted fixes of track.json (row = [t_epoch_ms, lat, lon, acc, speed, heading, accepted,
    seg_break_before]); None when there are fewer than two."""
    pts = [(f[1], f[2]) for f in fixes or []
           if len(f) >= 3 and _num(f[1]) is not None and _num(f[2]) is not None and (len(f) < 7 or f[6])]
    if len(pts) < 2:
        return None
    return round(sum(haversine_m(*a, *b) for a, b in zip(pts, pts[1:])) / 1000.0, 3)


def det_counts(dets: list) -> dict:
    out = {c: 0 for c in DET_CLASSES}
    for d in dets or []:
        c = d.get("class")
        if c in out:
            out[c] += 1
    return out


def listing_of(track: dict | None, dets: list | None) -> dict:
    return {"km": km_of_fixes((track or {}).get("fixes") or []), "n_detections": det_counts(dets or [])}


def summary(item: dict) -> dict:
    """The list row for one Drive item (the item already carries drive.json's fields, see routes.put_drive)."""
    d = clean(item)
    started, ended = _num(d.get("started_at")), _num(d.get("ended_at"))
    minutes = round((ended - started) / 60000.0, 2) if started is not None and ended is not None else None
    veh = d.get("vehicle")
    c = _counts(d)
    if c is not None:
        labels = {t: int(_num((c.get("n_labels") or {}).get(t)) or 0) for t in LABEL_TYPES}
        n_live = int(_num(c.get("n_live_events")) or 0)
    else:
        labels, n_live = label_counts(d), len(live_event_entries(d))
    listing = d.get("listing") if isinstance(d.get("listing"), dict) else {}
    prov = d.get("provenance")
    return {
        "drive_id": d.get("drive_id"), "device_id": d.get("device_id"), "device_name": device_name_of(d),
        "stage": stage_of(d),
        "vehicle": veh.get("class") if isinstance(veh, dict) else veh,
        "mount": d.get("mount"), "started_at": started, "ended_at": ended, "minutes": minutes,
        "km": listing.get("km"), "n_labels": labels, "n_live_events": n_live,
        "n_detections": listing.get("n_detections"),
        "status": STATUS_MAP.get(d.get("status") or "uploading", "uploading"),
        "simulated": bool(d.get("simulated")) or (isinstance(prov, str) and prov.lower() != "real"),
    }


# ---------------- detail ----------------
def _mono_to_epoch(clock_pairs):
    """A function t_mono_ms -> t_epoch_ms from the drive's clock pairs (piecewise fit), or None without pairs."""
    try:
        from sba.core.detect.clocks import fit_clock

        fit = fit_clock(clock_pairs or [])
    except (ValueError, TypeError):
        return None
    return lambda m: float(fit.to_epoch([m])[0])


def _event_epoch(e: dict, to_epoch):
    t = _num(e.get("t_epoch_ms"))
    m = _num(e.get("t_mono_ms"))
    if m is not None and to_epoch is not None:
        return to_epoch(m)
    return t


class _Fixes:
    def __init__(self, rows):  # rows = [(t_epoch_ms, lat, lon, speed_mps)] with lat/lon known
        rows = sorted(rows, key=lambda r: r[0])
        self.t = [r[0] for r in rows]
        self.rows = rows

    def nearest(self, t_ms, window_ms=FILL_WINDOW_MS):
        if t_ms is None or not self.t:
            return None
        i = bisect.bisect_left(self.t, t_ms)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(self.t) and abs(self.t[j] - t_ms) <= window_ms:
                if best is None or abs(self.t[j] - t_ms) < abs(self.t[best] - t_ms):
                    best = j
        return None if best is None else self.rows[best]


def fixes_from_track(track: dict | None) -> list[tuple]:
    out = []
    for f in (track or {}).get("fixes") or []:
        if len(f) < 3:
            continue
        t, lat, lon = _num(f[0]), _num(f[1]), _num(f[2])
        if t is None or lat is None or lon is None:
            continue
        out.append((t, lat, lon, _num(f[4]) if len(f) > 4 else None))
    return out


def fixes_from_chunks(chunks: list[dict]) -> list[tuple]:
    out = []
    for c in chunks:
        g = c.get("gps") or {}
        ts, lats, lons = g.get("t_epoch_ms") or [], g.get("lat") or [], g.get("lon") or []
        sp = g.get("speed_mps") or []
        for i in range(min(len(ts), len(lats), len(lons))):
            t, lat, lon = _num(ts[i]), _num(lats[i]), _num(lons[i])
            if t is None or lat is None or lon is None:
                continue
            out.append((t, lat, lon, _num(sp[i]) if i < len(sp) else None))
    return out


def decimate(rows: list, n_max: int = MAX_TRACK_POINTS) -> list:
    """At most n_max rows, evenly spaced by index, first and last kept."""
    if len(rows) <= n_max:
        return list(rows)
    step = (len(rows) - 1) / (n_max - 1)
    return [rows[round(k * step)] for k in range(n_max)]


def _r(v, nd):
    return None if v is None else round(v, nd)


def ml_of(det: dict) -> tuple:
    """(ml_p, ml_version) for one stored detection: as stored, or for a detection stored before run.py wrote ml_p,
    computed now from its stored features with the shipped model (both null without a model or with a null feature)."""
    if "ml_p" in det:
        return _num(det["ml_p"]), det.get("ml_version")
    from sba.core.detect import ml

    model = ml.load_model()
    p = ml.predict(det, model)
    return p, (ml.version_of(model) if p is not None else None)


def detail(item: dict, raw: dict | None, fix_rows: list[tuple], dets: list | None) -> dict:
    """The drive-detail body: {drive, track, labels, live_events, detections}. t_s = seconds since the drive's
    started_at (epoch ms; the first fix when started_at is missing)."""
    d = {**clean(raw or {}), **{k: v for k, v in clean(item).items() if v is not None}}
    fx = _Fixes(fix_rows)
    t0 = _num(d.get("started_at"))
    if t0 is None:
        t0 = fx.t[0] if fx.t else 0
    to_epoch = _mono_to_epoch(d.get("clock_pairs"))

    def ts(t_ms):
        return None if t_ms is None else round((t_ms - t0) / 1000.0, 2)

    def placed(t_ms, lat, lon):
        lat, lon = _num(lat), _num(lon)
        if lat is None or lon is None:
            f = fx.nearest(t_ms)
            lat, lon = (f[1], f[2]) if f else (None, None)
        return _r(lat, 7), _r(lon, 7)

    track = [[ts(t), _r(lat, 7), _r(lon, 7), _r(sp * 3.6, 1) if sp is not None else None]
             for t, lat, lon, sp in decimate(fx.rows)]
    labels = []
    for lb in d.get("passenger_labels") or []:
        if not isinstance(lb, dict):
            continue
        t = _event_epoch(lb, to_epoch)
        lat, lon = placed(t, lb.get("lat"), lb.get("lon"))
        labels.append({"t_s": ts(t), "type": lb.get("type"), "lat": lat, "lon": lon})
    live = []
    for e in live_event_entries(d):
        t = _event_epoch(e, to_epoch)
        lat, lon = placed(t, e.get("lat"), e.get("lon"))
        nb = e.get("notable")  # absent on drives recorded before the phone flagged pop-ups (2026-12-18 and older)
        live.append({"t_s": ts(t), "kind": e.get("kind"), "grade": _num(e.get("grade")),
                     "notable": nb if isinstance(nb, bool) else None, "lat": lat, "lon": lon,
                     "hit_len_m": _num(e.get("hit_len_m")), "hf_frac": _num(e.get("hf_frac"))})
    det_out = []
    for x in dets or []:
        t = _num(x.get("t_ms"))
        lat, lon = placed(t, x.get("lat"), x.get("lon"))
        ft = x.get("features") or {}
        mp, mv = ml_of(x)
        det_out.append({"t_s": ts(t), "class": x.get("class"), "lat": lat, "lon": lon,
                        "jolt_peak": _num(ft.get("jolt_peak")), "hit_len_m": _num(ft.get("hit_len_m")),
                        "hf_frac": _num(ft.get("hf_frac")),
                        "ml_p": mp, "ml_version": mv})
    return {"drive": summary(item), "track": track, "labels": labels, "live_events": live, "detections": det_out}
