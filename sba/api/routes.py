"""Framework-free API handlers (STACK-LOCAL §3.4, §7; Tier 1 rows only).

`handle(method, path, query, headers, body) -> (status, headers, body_bytes)`. `query` is a dict of str -> str,
`headers` a dict with any case keys, `body` bytes. Errors are `{"error": {"code", "message", ...}}`.
Writes (PUT drive, chunk url, blob PUT, complete) need `x-sba-passcode` equal to `SBA_WRITE_PASSCODE` OR a valid
`Authorization: Bearer <token>` from `POST /v1/auth/login`; with no passcode configured and no token every write is refused.
`GET /v1/drives` and `GET /v1/drives/{id}` need an admin's Bearer token (or the write passcode: the uploader polls with
it); a "user" token gets 403 there. Writes take any valid token (a user's Live map drive uploads like an admin's).

Conventions pinned here (also in docs/LEARNINGS.md):
- `GET /v1/hazards?bbox=minLon,minLat,maxLon,maxLat` (GeoJSON order); points are `[lon, lat]`.
- `min_state` ranks retired < candidate < unconfirmed = fading < confirmed; default `candidate` (retired is hidden
  unless `min_state=retired`). `s` and `state` are decayed to now (`now=<epoch ms>` overrides, for SIMULATED TIME).
- `PUT /v1/drives/{id}` repeated with a different body updates the record but never the server-managed fields
  (status, run_id, summary, quality, error) and answers 200.
"""
from __future__ import annotations

import gzip
import hmac
import json
import mimetypes
import re
import threading
import time
from pathlib import Path

from sba import config
from sba.api import auth as A
from sba.core import drives as DV
from sba.core.model import drive_key, hazard_key, run_key, strip_keys
from sba.core.severity.table import advised_for
from sba.core.trust.count import STATE_RANK, read_state
from sba.core.ulid import is_ulid
from sba.pipeline import steps as S

JSON = {"content-type": "application/json"}
SERVER_FIELDS = ("status", "run_id", "summary", "quality", "error", "version", "listing")
BLOB_RE = re.compile(r"^raw/([0-9A-HJKMNP-TV-Z]{26})/chunk-(\d{5})\.json\.gz$")
MAX_BLOB_BYTES = 32 * 1024 * 1024  # a guard against a runaway client, not a measured chunk size

_ports_lock = threading.Lock()
_ports_cache: dict[tuple, object] = {}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


def get_ports():
    """Ports for the current environment (rebuilt when SBA_DATA_DIR / SBA_SQLITE_PATH / adapters change)."""
    key = tuple(config.env(k) for k in ("SBA_DATA_DIR", "SBA_SQLITE_PATH", "SBA_STORAGE", "SBA_STORE",
                                        "SBA_WORKFLOW", "SBA_WORKFLOW_SYNC", "SBA_PARAMS", "SBA_API_BASE",
                                        "SBA_ROUTES"))
    with _ports_lock:
        if key not in _ports_cache:
            _ports_cache[key] = config.make_ports()
        return _ports_cache[key]


def _now_ms() -> int:
    return int(time.time() * 1000)


def _json(status: int, obj, extra_headers: dict | None = None):
    return status, {**JSON, **(extra_headers or {})}, json.dumps(obj, allow_nan=False).encode()


def _body_json(body: bytes) -> dict:
    if not body:
        return {}
    try:
        out = json.loads(body)
    except ValueError as e:
        raise ApiError(400, "bad_json", f"request body is not JSON: {e}") from None
    if not isinstance(out, dict):
        raise ApiError(400, "bad_json", "request body must be a JSON object")
    return out


def _write_passcode() -> str | None:
    try:
        return config.write_passcode()
    except Exception as e:  # noqa: BLE001  (SSM AccessDenied / throttling on AWS: a clear 503, not a bare 500)
        raise ApiError(503, "passcode_unavailable", f"cannot read the write passcode: {type(e).__name__}") from None


def _passcode_ok(headers: dict) -> bool:
    got = {k.lower(): v for k, v in headers.items()}.get("x-sba-passcode", "")
    if not got:
        return False
    want = _write_passcode()
    return bool(want) and hmac.compare_digest(str(got).encode(), want.encode())


def _token_claims(headers: dict) -> dict | None:
    if A.bearer(headers) is None:
        return None
    try:
        return A.claims_from_headers(headers)
    except A.AuthConfigError as e:
        raise ApiError(503, "auth_not_configured", str(e)) from None


def _token_user(headers: dict) -> str | None:
    c = _token_claims(headers)
    return c["u"] if c else None


def _require_write(headers: dict) -> None:
    has_pass = any(k.lower() == "x-sba-passcode" for k in headers)
    try:
        if _token_user(headers):
            return
    except ApiError:
        if not has_pass:  # a misconfigured auth secret must not block a phone that also sends the passcode
            raise
    want = _write_passcode()
    if not want:
        raise ApiError(403, "writes_disabled",
                       "writes are disabled: set SBA_WRITE_PASSCODE in .env on the laptop and restart the API "
                       "(or log in and send Authorization: Bearer <token>)")
    if not _passcode_ok(headers):
        raise ApiError(401, "bad_passcode", "missing or wrong x-sba-passcode header (or Bearer token)")


def _require_read(headers: dict) -> None:
    """Drive reads: an admin's Bearer token, or the write passcode (the phone's uploader polls GET /v1/drives/{id}).
    A valid "user" token is 403: the polished app never lists or opens drives (CONTRACTS §14)."""
    c = _token_claims(headers)
    if c and c["r"] == "admin":
        return
    if _passcode_ok(headers):
        return
    if c:
        raise ApiError(403, "admin_only", "past drives are for the admin login only")
    raise ApiError(401, "auth_required", "log in (POST /v1/auth/login) and send Authorization: Bearer <token>")


def _require_login(headers: dict) -> None:
    """Any logged-in role (admin or user) or the write passcode: features both apps use (e.g. POST /v1/route)."""
    if _token_claims(headers) or _passcode_ok(headers):
        return
    raise ApiError(401, "auth_required", "log in (POST /v1/auth/login) and send Authorization: Bearer <token>")


def _drive_or_404(ports, drive_id: str) -> dict:
    it = ports.store.get(*drive_key(drive_id))
    if it is None:
        raise ApiError(404, "not_found", f"unknown drive {drive_id}")
    return it


def _check_drive_id(drive_id: str) -> None:
    if not is_ulid(drive_id):
        raise ApiError(400, "bad_drive_id", "drive id must be a 26-character ULID")


# ---------------- handlers ----------------
def health(ports, **_):
    wf = getattr(ports.workflow, "kind", config.env("SBA_WORKFLOW", "inproc"))
    return _json(200, {"ok": True, "adapters": {"storage": config.env("SBA_STORAGE", "local"),
                                                "store": config.env("SBA_STORE", "sqlite"), "workflow": wf},
                       "params_version": ports.params.get("params_version"),
                       "params_hash": ports.params.get("params_hash"), "git_sha": config.git_sha()})


def get_config(ports, **_):
    t = ports.params["trust"]
    region = ports.params["pack"]["region"]
    provider = config.env("VITE_MAP_PROVIDER", "osm")
    return _json(200, {"map": {"provider": provider, "style_url": None,
                               "tiles": ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"] if provider == "osm"
                               else None,
                               "attribution": "© OpenStreetMap contributors"},
                       "pack_url": f"/packs/{region}/latest.json", "voice_manifest_url": "/voice/manifest.json",
                       "thresholds": {"speak": t["speak"], "chime": t["chime"]}})


def put_drive(ports, drive_id, headers, body, **_):
    _require_write(headers)
    _check_drive_id(drive_id)
    rec = _body_json(body)
    if rec.get("drive_id", drive_id) != drive_id:
        raise ApiError(400, "drive_id_mismatch", "drive_id in the body differs from the path")
    if rec.get("schema", "sba.drive/1") != "sba.drive/1":
        raise ApiError(400, "bad_schema", "schema must be sba.drive/1")
    rec = {k: v for k, v in rec.items() if k not in SERVER_FIELDS and k not in ("pk", "sk")}
    rec["drive_id"] = drive_id
    rec.setdefault("schema", "sba.drive/1")
    pk, sk = drive_key(drive_id)
    cur = ports.store.get(pk, sk)
    out = {"drive_id": drive_id, "chunk_prefix": f"raw/{drive_id}/"}
    item = DV.item_fields(rec)  # the full record goes to raw drive.json; the item drops the growing arrays
    if cur is None:
        ports.storage.put_bytes(f"raw/{drive_id}/drive.json", json.dumps(rec).encode(), "application/json")
        ports.store.update(pk, sk, set_={**item, "status": "uploading"})
        return _json(201, out)
    have = {k: v for k, v in strip_keys(cur).items()
            if k not in SERVER_FIELDS and not (k in DV.ITEM_DROP and v is None)}
    if DV.clean(have) != DV.clean(item):
        ports.storage.put_bytes(f"raw/{drive_id}/drive.json", json.dumps(rec).encode(), "application/json")
        # an item written before the slimming may still hold the arrays: null them (readers skip None)
        ports.store.update(pk, sk, set_={**item, **{k: None for k in DV.ITEM_DROP if cur.get(k) is not None}})
    return _json(200, out)


def chunk_url(ports, drive_id, seq, headers, body, **_):
    _require_write(headers)
    _check_drive_id(drive_id)
    _drive_or_404(ports, drive_id)
    req = _body_json(body)
    ct = req.get("content_type") or "application/gzip"
    return _json(200, ports.storage.presign_put(S.chunk_key(drive_id, int(seq)), ct))


def put_blob(ports, key, headers, body, **_):
    _require_write(headers)
    m = BLOB_RE.match(key)
    if not m:
        raise ApiError(400, "bad_key", "only raw/<drive_id>/chunk-<seq:05>.json.gz can be uploaded")
    _drive_or_404(ports, m.group(1))
    if len(body) > MAX_BLOB_BYTES:
        raise ApiError(413, "too_large", "chunk too large")
    if body[:2] != b"\x1f\x8b":
        raise ApiError(400, "not_gzip", "a chunk must be gzip")
    ports.storage.put_bytes(key, body, "application/gzip")
    return _json(200, {"ok": True, "key": key, "bytes": len(body)})


def _running_runs(ports) -> list[str]:
    out = []
    for it in ports.store.scan_prefix("RUN#"):
        if it.get("status") != "RUNNING":
            continue
        alive = getattr(ports.workflow, "is_running", None)
        if alive is not None and not alive(it["run_id"]):
            # Not running any more. On Step Functions it may simply have finished with nobody polling: take the
            # workflow's own final status first (re-read), and only call it interrupted if that is unknown.
            st = None
            try:
                st = (ports.workflow.status(it["run_id"]) or {}).get("status")
            except Exception:  # noqa: BLE001
                st = None
            if st in ("SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED"):
                cur = ports.store.get(it["pk"], it["sk"]) if "pk" in it else None
                ports.store.put({**(cur or it), "status": st, "ended_at": (cur or it).get("ended_at") or _now_ms()})
                continue
            # left RUNNING by a process that stopped: never block uploads on it
            ports.store.put({**it, "status": "FAILED", "error": "interrupted (the API process stopped mid-run)",
                             "ended_at": _now_ms()})
            S.set_drive(ports, it["drive_id"], status="failed", error="interrupted")
            continue
        out.append(it["run_id"])
    return out


def complete(ports, drive_id, headers, body, **_):
    _require_write(headers)
    _check_drive_id(drive_id)
    drive = _drive_or_404(ports, drive_id)
    req = _body_json(body)
    n = req.get("n_chunks", drive.get("n_chunks"))
    if not isinstance(n, int) or n < 1:
        raise ApiError(400, "bad_n_chunks", "n_chunks must be a positive integer")
    attempt = req.get("attempt", 1)
    if not isinstance(attempt, int) or attempt < 1:
        raise ApiError(400, "bad_attempt", "attempt must be a positive integer")
    run_id = f"{drive_id}-a{attempt}"
    kind = getattr(ports.workflow, "kind", "inproc")
    running = _running_runs(ports)  # also marks runs left RUNNING by a stopped process as FAILED
    if ports.store.get(*run_key(run_id)) is not None:  # idempotent retry of the same attempt
        return _json(202, {"run_id": run_id, "workflow": kind, "console_url": None})
    missing = S.missing_chunks(ports.storage, drive_id, n)
    if missing:
        raise ApiError(409, "missing_chunks", f"{len(missing)} chunk(s) not uploaded", missing=missing)
    running = [r for r in running if r != run_id]
    if running:
        raise ApiError(409, "run_in_progress", f"run {running[0]} is still RUNNING; retry when it ends",
                       run_id=running[0])
    upd = {"n_chunks": n}
    if req.get("ended_at") is not None:
        upd["ended_at"] = req["ended_at"]
    S.set_drive(ports, drive_id, **upd)
    raw_key = f"raw/{drive_id}/drive.json"
    if ports.storage.exists(raw_key):
        rec = json.loads(ports.storage.get_bytes(raw_key))
        if any(rec.get(k) != v for k, v in upd.items()):
            rec.update(upd)
            ports.storage.put_bytes(raw_key, json.dumps(rec).encode(), "application/json")
    ports.workflow.start(run_id, {"drive_id": drive_id, "n_chunks": n})
    return _json(202, {"run_id": run_id, "workflow": kind, "console_url": None})


def _read_json_opt(storage, key: str):
    """JSON at `key`, or None when it is missing (or unreadable, e.g. S3 AccessDenied for a missing key)."""
    try:
        if not storage.exists(key):
            return None
        return json.loads(storage.get_bytes(key))
    except Exception:  # noqa: BLE001
        return None


def _cached_listing(ports, it: dict) -> dict:
    """`listing` (km, detection counts) for a processed drive; filled once from the derived files for drives
    processed before the merge step wrote it, then cached on the Drive item."""
    if isinstance(it.get("listing"), dict) or it.get("status") != "done":
        return it
    did = it.get("drive_id")
    track = _read_json_opt(ports.storage, S.derived_key(did, "track.json"))
    dets = _read_json_opt(ports.storage, S.derived_key(did, "detections.json"))
    if track is None and dets is None:
        return it
    listing = DV.listing_of(track, dets)
    try:
        S.set_drive(ports, did, listing=listing)
    except Exception:  # noqa: BLE001  (a read never fails because the cache write did)
        pass
    return {**it, "listing": listing}


def _raw_fixes(ports, drive_id: str) -> list[tuple]:
    """GPS fixes straight from the raw chunks, one chunk in memory at a time (only for the drive-detail page of a
    drive that is not processed yet; the uploader's status poll never comes here)."""
    out: list[tuple] = []
    try:
        keys = ports.storage.list(f"raw/{drive_id}/chunk-")
    except Exception:  # noqa: BLE001
        return out
    for k in keys:
        try:
            out.extend(DV.fixes_from_chunks([json.loads(gzip.decompress(ports.storage.get_bytes(k)))]))
        except Exception:  # noqa: BLE001
            continue
    return out


def list_drives(ports, query, headers, **_):
    _require_read(headers)
    try:
        limit = int(query.get("limit") or 100)
    except ValueError:
        raise ApiError(400, "bad_limit", "limit must be an integer") from None
    limit = max(1, min(limit, 1000))
    want_dev = query.get("device_id") or None
    want_stage = query.get("stage") or None
    if want_stage is not None and want_stage not in DV.STAGES:
        raise ApiError(400, "bad_stage", f"stage must be one of {list(DV.STAGES)}")
    rows = []
    for it in ports.store.scan_prefix("DRIVE#"):
        if it.get("sk") != "META" or not it.get("drive_id"):
            continue
        rows.append(DV.summary(_cached_listing(ports, it)))
    rows.sort(key=lambda r: (r["started_at"] or 0, r["drive_id"]), reverse=True)
    devices: dict[str, dict] = {}
    for r in rows:  # newest first: the first non-null name seen is the device's latest
        dv = devices.setdefault(r["device_id"], {"device_id": r["device_id"], "device_name": None, "n_drives": 0})
        dv["n_drives"] += 1
        if dv["device_name"] is None and r["device_name"]:
            dv["device_name"] = r["device_name"]
    out = [r for r in rows if (want_dev is None or r["device_id"] == want_dev)
           and (want_stage is None or r["stage"] == want_stage)][:limit]
    return _json(200, {"drives": out, "devices": list(devices.values())})


def get_drive(ports, drive_id, headers, query=None, **_):
    _require_read(headers)
    it = _drive_or_404(ports, drive_id)
    it = _cached_listing(ports, it)
    sm = it.get("summary") or {}
    q = it.get("quality") or {}
    raw = _read_json_opt(ports.storage, f"raw/{drive_id}/drive.json")
    track = _read_json_opt(ports.storage, S.derived_key(drive_id, "track.json"))
    # Before processing there is no track.json. Reading every raw chunk is slow on a long drive, so it happens only
    # when the drive-detail page asks (`?track=raw`); the uploader's status poll gets an empty track.
    if track:
        fixes = DV.fixes_from_track(track)
    elif (query or {}).get("track") == "raw":
        fixes = _raw_fixes(ports, drive_id)
    else:
        fixes = []
    dets = _read_json_opt(ports.storage, S.derived_key(drive_id, "detections.json"))
    body = DV.detail(it, raw, fixes, dets if isinstance(dets, list) else [])
    # Legacy top-level fields: the phone's uploader polls this route and reads `status` ("done") and `summary`.
    body.update({"drive_id": drive_id, "status": it.get("status"), "run_id": it.get("run_id"),
                 "error": it.get("error"), "provenance": it.get("provenance"),
                 "quality": {"rate_hz": q.get("rate_hz"), "level": q.get("level"),
                             "gps_acc_p50": q.get("gps_acc_p50")},
                 "summary": {"duration_s": sm.get("duration_s"), "detections": sm.get("detections"),
                             "hits": sm.get("hits"), "cleans": sm.get("cleans"),
                             "new_hazards": sm.get("new_hazards")}})
    return _json(200, DV.clean(body))


def login(ports, body, **_):
    req = _body_json(body)
    try:
        role = A.check_login(req.get("username"), req.get("password"))
        if not role:
            return _json(401, {"error": {"code": "bad_login", "message": "wrong username or password"}})
        user = str(req.get("username"))
        token, exp = A.make_token(user, role=role)
    except A.AuthConfigError as e:
        raise ApiError(503, "auth_not_configured", str(e)) from None
    return _json(200, {"token": token, "user": user, "role": role, "expires_at_ms": exp})


def public_get(ports, kind, rest, **_):
    """`GET /v1/packs/...` and `/v1/voice/...`: the public bucket's files through the API (the Amplify host rewrites
    `/packs/<*>` here; there is no CloudFront). No auth: the same files are public."""
    key = f"pub/{kind}/{rest}"
    try:
        data = ports.storage.get_bytes(key)
    except (KeyError, ValueError, FileNotFoundError, IsADirectoryError):
        raise ApiError(404, "not_found", f"no such file /{kind}/{rest}") from None
    except Exception as e:  # noqa: BLE001  (S3 AccessDenied for a missing key without ListBucket)
        code = str(getattr(e, "response", {}).get("Error", {}).get("Code", ""))
        if code in ("AccessDenied", "403", "NoSuchKey", "404", "NotFound"):
            raise ApiError(404, "not_found", f"no such file /{kind}/{rest}") from None
        raise
    name = rest.rsplit("/", 1)[-1]
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if name.endswith(".m4a"):
        ctype = "audio/mp4"
    hdrs = {"content-type": ctype}
    if name in ("latest.json", "manifest.json"):
        hdrs["cache-control"] = "no-cache"
    return 200, hdrs, data


def get_run(ports, run_id, **_):
    _running_runs(ports)
    st = ports.workflow.status(run_id)
    if st.get("status") == "UNKNOWN":
        raise ApiError(404, "not_found", f"unknown run {run_id}")
    return _json(200, st)


def _now_from(query) -> int:
    v = query.get("now")
    if v in (None, ""):
        return _now_ms()
    try:
        return int(v)
    except ValueError:
        raise ApiError(400, "bad_now", "now must be epoch ms") from None


def _hazard_view(hz: dict, now: int, params: dict) -> dict:
    s, state = read_state(hz, now, params)
    v, reason = advised_for(hz.get("severity"), state)
    return {"s_now": s, "state_now": state, "advised_speed_kmh": v, "reason": reason}


def list_hazards(ports, query, **_):
    now = _now_from(query)
    min_state = query.get("min_state") or "candidate"
    if min_state not in STATE_RANK:
        raise ApiError(400, "bad_min_state", f"min_state must be one of {sorted(STATE_RANK)}")
    bbox = None
    if query.get("bbox"):
        try:
            bbox = [float(x) for x in query["bbox"].split(",")]
            assert len(bbox) == 4
        except (ValueError, AssertionError):
            raise ApiError(400, "bad_bbox", "bbox must be minLon,minLat,maxLon,maxLat") from None
    feats = []
    for hz in sorted(S.all_hazards(ports.store, ports.params["pack"]["region"]), key=lambda h: h["hazard_id"]):
        if hz.get("status", "active") != "active":
            continue
        if bbox and not (bbox[0] <= hz["lon"] <= bbox[2] and bbox[1] <= hz["lat"] <= bbox[3]):
            continue
        view = _hazard_view(hz, now, ports.params)
        if STATE_RANK[view["state_now"]] < STATE_RANK[min_state]:
            continue
        sev = hz.get("severity") or {}
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [hz["lon"], hz["lat"]]},
                      "properties": {"id": hz["hazard_id"], "class": hz["class"], "grade": sev.get("grade"),
                                     "advised_speed_kmh": view["advised_speed_kmh"], "s": round(view["s_now"], 4),
                                     "state": view["state_now"], "n_hit": hz.get("n_hit", 0),
                                     "n_clean": hz.get("n_clean", 0), "last_seen": hz.get("last_seen"),
                                     "heading_deg": hz["heading_deg"], "provenance": hz.get("provenance")}})
    return _json(200, {"type": "FeatureCollection", "features": feats, "now": now})


def get_hazard(ports, hazard_id, query, **_):
    parts = hazard_id.split("_")
    if len(parts) != 3 or parts[0] != "hz":
        raise ApiError(404, "not_found", f"unknown hazard {hazard_id}")
    it = ports.store.get(*hazard_key(hazard_id))
    if it is None:
        raise ApiError(404, "not_found", f"unknown hazard {hazard_id}")
    now = _now_from(query)
    out = strip_keys(it)
    view = _hazard_view(it, now, ports.params)
    out["s_now"] = view["s_now"]
    out["state_now"] = view["state_now"]
    out["severity"] = {**(out.get("severity") or {}), "advised_speed_kmh": view["advised_speed_kmh"],
                       "reason": view["reason"]}
    out["passes"] = [strip_keys(p) for p in sorted(ports.store.query(f"HZ#{hazard_id}", "PASS#"),
                                                   key=lambda p: (p["t_ms"], p["drive_id"], p["crossing_seq"]))]
    return _json(200, out)


def eval_latest(ports, **_):
    it = ports.store.get("EVAL#latest", "META")
    if it is None:
        raise ApiError(404, "not_found", "no evaluation yet: run `make prove` on labelled real drives")
    return _json(200, strip_keys(it))


METRICS_FILL_MAX = 25  # a latency guard for one request (design limit, not a measurement)


def get_metrics(ports, headers, query=None, **_):
    """Project numbers for the /metrics page (CONTRACTS §16): any login, like POST /v1/route. One scan of Drive items,
    one of Run items, the published pack and the shipped ML model's evaluation block; no workflow API call. The only
    per-drive file reads are the one-time `listing` fills below."""
    _require_login(headers)
    from sba.core import metrics as MT
    from sba.core.detect import ml as ML

    drives = [it for it in ports.store.scan_prefix("DRIVE#") if it.get("sk") == "META" and it.get("drive_id")]
    # A processed drive from before the merge step wrote `listing` gets it filled once (cached on the Drive item, as
    # GET /v1/drives does); capped per call so one request never reads many drives' files.
    todo = [i for i, it in enumerate(drives) if it.get("status") == "done" and not isinstance(it.get("listing"), dict)]
    for i in todo[:METRICS_FILL_MAX]:
        drives[i] = _cached_listing(ports, drives[i])
    runs = [it for it in ports.store.scan_prefix("RUN#") if it.get("sk", "META") == "META"]
    pack = _read_json_opt(ports.storage, f"pub/packs/{ports.params['pack']['region']}/latest.json")
    now = _now_from(query or {})
    return _json(200, DV.clean(MT.compute(drives, runs, pack, ML.load_model(), now_ms=now,
                                          trust=ports.params.get("trust"))))


ROUTES = [
    ("GET", re.compile(r"^/v1/metrics$"), get_metrics),
    ("GET", re.compile(r"^/v1/health$"), health),
    ("GET", re.compile(r"^/v1/config$"), get_config),
    ("PUT", re.compile(r"^/v1/drives/(?P<drive_id>[^/]+)$"), put_drive),
    ("POST", re.compile(r"^/v1/drives/(?P<drive_id>[^/]+)/chunks/(?P<seq>\d{1,5})/url$"), chunk_url),
    ("POST", re.compile(r"^/v1/drives/(?P<drive_id>[^/]+)/complete$"), complete),
    ("GET", re.compile(r"^/v1/drives/(?P<drive_id>[^/]+)$"), get_drive),
    ("GET", re.compile(r"^/v1/drives$"), list_drives),
    ("POST", re.compile(r"^/v1/auth/login$"), login),
    ("GET", re.compile(r"^/v1/(?P<kind>packs|voice)/(?P<rest>.+)$"), public_get),
    ("PUT", re.compile(r"^/v1/_blob/(?P<key>.+)$"), put_blob),
    ("GET", re.compile(r"^/v1/runs/(?P<run_id>[^/]+)$"), get_run),
    ("GET", re.compile(r"^/v1/hazards$"), list_hazards),
    ("GET", re.compile(r"^/v1/hazards/(?P<hazard_id>[^/]+)$"), get_hazard),
    ("GET", re.compile(r"^/v1/eval/latest$"), eval_latest),
]


# ---------------- label routes (laptop only; docs/CONTRACTS.md §11). Appended by the label work package. -------------
# sba.api.label is imported lazily: `make bundle` leaves sba/eval out of the Lambda zip.
def _label_call(fn_name: str, *args):
    if config.env("SBA_STORAGE", "local") != "local":  # before the import: sba/eval is not in the Lambda zip
        raise ApiError(404, "laptop_only", "the label routes run on the laptop's local API only")
    from sba.api import label as LB

    try:
        return getattr(LB, fn_name)(*args)
    except LB.LabelError as e:
        raise ApiError(e.status, e.code, e.message) from None


def label_drives(ports, **_):
    return _json(200, _label_call("list_drives", ports))


def label_trace(ports, drive_id, **_):
    _check_drive_id(drive_id)
    return _json(200, _label_call("trace", ports, drive_id))


def label_get(ports, drive_id, **_):
    _check_drive_id(drive_id)
    return _json(200, _label_call("get_labels", ports, drive_id))


def label_put(ports, drive_id, headers, body, **_):
    _require_write(headers)
    _check_drive_id(drive_id)
    return _json(200, _label_call("put_labels", ports, drive_id, _body_json(body)))


def label_sync_put(ports, drive_id, headers, body, **_):
    _require_write(headers)
    _check_drive_id(drive_id)
    return _json(200, _label_call("put_sync", ports, drive_id, _body_json(body)))


ROUTES += [
    ("GET", re.compile(r"^/v1/label/drives$"), label_drives),
    ("GET", re.compile(r"^/v1/label/(?P<drive_id>[^/]+)/trace$"), label_trace),
    ("GET", re.compile(r"^/v1/label/(?P<drive_id>[^/]+)/labels$"), label_get),
    ("PUT", re.compile(r"^/v1/label/(?P<drive_id>[^/]+)/labels$"), label_put),
    ("PUT", re.compile(r"^/v1/label/(?P<drive_id>[^/]+)/sync$"), label_sync_put),
]


# ---------------- Navigate: POST /v1/route (docs/CONTRACTS.md §15). Appended by the navigate work package. ------------
MAX_ROUTE_KM = 60.0  # a guard for a city demo (straight-line distance), not a service limit
# Cost cap for the billed route provider (design limits, not measurements; per process = per warm Lambda instance):
ROUTE_CACHE_TTL_S = 600        # a provider answer is reused for 10 min ...
ROUTE_CACHE_ROUND_M = 50.0     # ... for any from/to that round to the same ~50 m cell
ROUTE_CACHE_MAX = 500          # entries kept (oldest dropped first)
ROUTE_CALLS_PER_HOUR = 60      # POST /v1/route calls per client per hour (cache hits included), else 429
DRIVEN_RELIST_S = 600          # how often the drive-coverage grid looks for newly processed drives
CLIENT_IP_HEADER = "x-sba-client-ip"  # set by lambda_http / local_server from the connection; a client's value is dropped


class _NavState:
    """Per-ports (per-process) Navigate state: the provider-answer cache, the rate limiter, the drive-coverage grid."""

    def __init__(self):
        from sba.core.navigate import DrivenGrid

        self.lock = threading.Lock()
        self.cache: dict[tuple, tuple[int, list]] = {}
        self.calls: dict[str, list[int]] = {}
        self.grid = DrivenGrid()
        self.grid_keys: set[str] = set()
        self.grid_checked_ms = 0
        self.grid_error: str | None = None


def _nav_state(ports) -> _NavState:
    st = getattr(ports, "nav_state", None)
    if st is None:
        with _ports_lock:
            st = getattr(ports, "nav_state", None)
            if st is None:
                st = ports.nav_state = _NavState()
    return st


def _driven_grid(ports, st: _NavState):
    """The coverage grid from every processed drive's derived/<id>/track.json (read through the storage port), built
    on first use and extended with new drives at most every DRIVEN_RELIST_S. A failed listing is retried next call."""
    now = _now_ms()
    with st.lock:
        if st.grid_checked_ms and now - st.grid_checked_ms < DRIVEN_RELIST_S * 1000:
            return st.grid
        try:
            keys = [k for k in ports.storage.list("derived/") if k.endswith("/track.json")]
        except Exception as e:  # noqa: BLE001
            st.grid_error = f"listing derived/ failed: {type(e).__name__}"
            return st.grid
        for k in sorted(set(keys) - st.grid_keys):
            tr = _read_json_opt(ports.storage, k)
            if isinstance(tr, dict) and isinstance(tr.get("fixes"), list):
                st.grid.add_fixes(tr["fixes"])
                st.grid_keys.add(k)
        st.grid_error = None
        st.grid_checked_ms = now
        return st.grid


def _cell(lat: float, lon: float) -> tuple[int, int]:
    import math

    k = 111_320.0 / ROUTE_CACHE_ROUND_M
    return round(lat * k), round(lon * k * math.cos(math.radians(lat)))


def _rate_key(headers: dict) -> str:
    tok = A.bearer(headers)
    if tok and _token_user(headers):
        import hashlib

        return "token:" + hashlib.sha256(tok.encode()).hexdigest()[:16]
    ip = {k.lower(): v for k, v in headers.items()}.get(CLIENT_IP_HEADER) or "unknown"
    return "ip:" + str(ip)


def _rate_limited(st: _NavState, key: str) -> int | None:
    """Count one call for `key`; seconds until a slot frees up when it is over ROUTE_CALLS_PER_HOUR, else None."""
    now = _now_ms()
    with st.lock:
        q = [t for t in st.calls.get(key, []) if now - t < 3_600_000]
        if len(q) >= ROUTE_CALLS_PER_HOUR:
            st.calls[key] = q
            return max(1, int((q[0] + 3_600_000 - now) / 1000) + 1)
        q.append(now)
        st.calls[key] = q
        return None


def _point(req: dict, name: str) -> tuple[float, float]:
    p = req.get(name)
    try:
        lat, lon = float(p["lat"]), float(p["lon"])
    except (TypeError, KeyError, ValueError):
        raise ApiError(400, "bad_point", f"{name} must be {{\"lat\": <number>, \"lon\": <number>}}") from None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):  # NaN fails these comparisons too
        raise ApiError(400, "bad_point", f"{name} is out of range")
    return lat, lon


def plan_route(ports, headers, body, **_):
    """Up to 3 car routes from `from` to `to`, each scored by the published pack's breakers (on the part of the route
    recorded drives cover) and SIMULATED road quality."""
    _require_login(headers)  # each call can cost an Amazon Location request: logged-in users (any role) only
    from sba.adapters.aws.location_routes import RouteProviderError
    from sba.core import navigate as NV
    from sba.core.geo.direction import dist_m
    from sba.sim import road_quality as RQ

    req = _body_json(body)
    a, b = _point(req, "from"), _point(req, "to")
    d = dist_m(a[0], a[1], b[0], b[1])
    if d < 50.0:
        raise ApiError(400, "too_close", "start and destination are less than 50 m apart")
    if d > MAX_ROUTE_KM * 1000.0:
        raise ApiError(400, "too_far", f"start and destination are more than {MAX_ROUTE_KM:g} km apart")
    st = _nav_state(ports)
    wait_s = _rate_limited(st, _rate_key(headers))
    if wait_s is not None:
        return _json(429, {"error": {"code": "rate_limited", "retry_after_s": wait_s,
                                     "message": f"more than {ROUTE_CALLS_PER_HOUR} route requests in an hour; "
                                                f"try again in {wait_s} s"}},
                     {"retry-after": str(wait_s)})
    provider = getattr(ports, "routes", None)
    if provider is None:
        try:
            provider = ports.routes = config.make_routes(config.env("SBA_ROUTES", "local"), ports.storage)
        except Exception as e:  # noqa: BLE001  (bad SBA_ROUTES, profile guard, boto3 without geo-routes): 503, not 500
            raise ApiError(503, "routes_not_configured", f"{type(e).__name__}: {e}") from None
    key = (provider.source, *_cell(*a), *_cell(*b))
    now = _now_ms()
    with st.lock:
        hit = st.cache.get(key)
        raw = hit[1] if hit and hit[0] > now else None
    cached = raw is not None
    if raw is None:
        try:
            raw = provider.routes(a, b, 2)
        except RouteProviderError as e:
            raise ApiError(502, "routes_unavailable", str(e)) from None
        if raw:
            with st.lock:
                for k in [k for k, v in st.cache.items() if v[0] <= now]:
                    del st.cache[k]
                while len(st.cache) >= ROUTE_CACHE_MAX:
                    del st.cache[min(st.cache, key=lambda k: st.cache[k][0])]
                st.cache[key] = (now + ROUTE_CACHE_TTL_S * 1000, raw)
    if not raw:
        raise ApiError(404, "no_route", "no car route found between these points")
    region = ports.params["pack"]["region"]
    pack = _read_json_opt(ports.storage, f"pub/packs/{region}/latest.json") or {}
    hazards = pack.get("hazards") if isinstance(pack.get("hazards"), list) else []
    grid = _driven_grid(ports, st)
    routes = NV.score_routes(raw, hazards, RQ.quality, poor_below=RQ.POOR_BELOW, is_driven=grid.is_driven)
    prov = pack.get("provenance") if pack else None
    return _json(200, {
        "from": {"lat": a[0], "lon": a[1]}, "to": {"lat": b[0], "lon": b[1]},
        "quality_source": "SIMULATED",
        "routes_source": provider.source,
        "routes_cached": cached,
        "breakers_source": {"pack_version": pack.get("version"), "provenance": prov,
                            "simulated": prov == "SIMULATED",
                            "n_breakers_in_pack": sum(1 for h in hazards if h.get("t") == "breaker")},
        "coverage": {"n_drives": grid.n_tracks, "driven_near_m": NV.DRIVEN_NEAR_M,
                     "mapped_min_frac": NV.MAPPED_MIN_FRAC, "error": st.grid_error},
        "scoring": {"formula": NV.FORMULA, "w_breaker_min": NV.W_BREAKER_MIN, "w_poor_km_min": NV.W_POOR_KM_MIN,
                    "poor_below": RQ.POOR_BELOW, "sample_m": NV.SAMPLE_M, "breaker_near_m": NV.BREAKER_NEAR_M,
                    "heading_tol_deg": NV.HEADING_TOL_DEG, "mapped_min_frac": NV.MAPPED_MIN_FRAC},
        "routes": routes,
    })


ROUTES += [("POST", re.compile(r"^/v1/route$"), plan_route)]


# ---------------- Crash alert: POST /v1/alerts (docs/CONTRACTS.md §17). ------------------------------------------------
ALERT_MAX_BYTES = 4096


def post_alert(ports, headers, body, **_):
    """Store one crash alert (the countdown expired or the driver pressed Send now). Any login; nobody is notified yet."""
    _require_login(headers)
    if len(body or b"") > ALERT_MAX_BYTES:
        raise ApiError(413, "too_large", f"alert body over {ALERT_MAX_BYTES} bytes")
    a = _body_json(body)

    def num(k):
        v = a.get(k)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    lat, lon = num("lat"), num("lon")
    if (lat is not None and not -90 <= lat <= 90) or (lon is not None and not -180 <= lon <= 180):
        raise ApiError(400, "bad_alert", "lat/lon out of range")
    now = _now_ms()
    from sba.core.ulid import new_ulid
    alert_id = new_ulid(now)
    rec = {"alert_id": alert_id, "received_ms": now, "user": _token_user(headers),
           "kind": str(a.get("kind") or "unknown")[:32], "t_epoch_ms": num("t_epoch_ms"),
           "lat": lat, "lon": lon, "speed_kmh": num("speed_kmh"), "peak_g": num("peak_g"),
           "reasons": [str(r)[:64] for r in (a.get("reasons") or [])][:10]}
    day = time.strftime("%Y-%m-%d", time.gmtime(now / 1000))
    ports.storage.put_bytes(f"derived/alerts/{day}/{alert_id}.json", json.dumps(rec).encode(), "application/json")
    return _json(201, {"alert_id": alert_id, "stored": True, "notified": []})


ROUTES += [("POST", re.compile(r"^/v1/alerts$"), post_alert)]


def handle(method: str, path: str, query: dict | None = None, headers: dict | None = None, body: bytes = b"",
           ports=None):
    method = method.upper()
    query = query or {}
    headers = headers or {}
    path = "/" + path.lstrip("/") if path else "/"
    matched_path = False
    for m, rx, fn in ROUTES:
        g = rx.match(path)
        if not g:
            continue
        matched_path = True
        if m != method:
            continue
        try:
            p = ports or get_ports()
            return fn(p, **g.groupdict(), query=query, headers=headers, body=body or b"")
        except ApiError as e:
            return _json(e.status, {"error": {"code": e.code, "message": e.message, **e.extra}})
    if matched_path:
        return _json(405, {"error": {"code": "method_not_allowed", "message": f"{method} not allowed on {path}"}})
    return _json(404, {"error": {"code": "not_found", "message": f"no route {method} {path}"}})


def public_file(path: str) -> Path | None:
    """The file under $SBA_DATA_DIR/public for a static `/packs/...` or `/voice/...` path, or None."""
    if not path.startswith(("/packs/", "/voice/")):
        return None
    root = (config.data_dir() / "public").resolve()
    f = (root / path.lstrip("/")).resolve()
    if root not in f.parents or not f.is_file():
        return None
    return f
