# Tier 1 contracts (the shapes every component shares)

Status: written Dec 17 night by the overnight build (W1), before the components were built in parallel. It pins down
the shapes that SPEC §14 and STACK-LOCAL §7 leave open. Where it repeats the SPEC, the SPEC wins; where it adds a detail
(marked **ADDED**), this file is the source of truth and a line in `docs/LEARNINGS.md` says so.

Units: time in epoch ms unless the name ends `_mono_ms`; distances m; speeds m/s (km/h only in `_kmh` fields);
accelerations m/s². Every record carries `schema` and `provenance` (`real` | `open-data` | `SIMULATED`).

## 1. Raw drive on disk (`raw/<drive_id>/`)
```
raw/<drive_id>/drive.json               SPEC §14.1 (sba.drive/1)
raw/<drive_id>/chunk-00000.json.gz      SPEC §14.2 (sba.chunk/1), seq from 0, 5 digits
raw/<drive_id>/chunk-00001.json.gz      ...
```
**Chunk JSON** (gzip). **ADDED:** the header fields `schema`, `drive_id`, `seq`, `t0_mono_ms`, `t1_mono_ms`. The phone also sets `privacy_trimmed: true` on every chunk once the
SPEC §3.5 trim has been applied, so it is never applied twice.
```json
{"schema": "sba.chunk/1", "drive_id": "01J...", "seq": 0, "t0_mono_ms": 1234.5, "t1_mono_ms": 61234.5,
 "imu": {"t_mono_ms": [], "ax": [], "ay": [], "az": [],
         "lax": [] , "lay": [], "laz": [],
         "gx": [], "gy": [], "gz": [], "interval_ms": []},
 "gps": {"t_epoch_ms": [], "t_recv_mono_ms": [], "lat": [], "lon": [], "acc_m": [],
         "speed_mps": [], "heading_deg": []}}
```
- `ax/ay/az` = `accelerationIncludingGravity` (m/s², the primary signal). `lax/lay/laz` = `acceleration` (nullable
  per sample: `null` entries allowed; the whole array may be `null` if the device never sends it).
- `gx, gy, gz` = rotation rate in deg/s, stored per SPEC §8.1 as `gz = alpha`, `gx = beta`, `gy = gamma`. Nullable like
  `lax`.
- `interval_ms` = `event.interval` as the browser reports it (some browsers have reported seconds; the recorder stores
  it raw and the detector never trusts it, it measures the rate from `t_mono_ms` deltas).
- GPS `speed_mps`/`heading_deg` entries may be `null`; negative speed is stored as `null`.
- GPS `lat`/`lon` entries may be `null`: the phone's privacy trim (SPEC §3.5) nulls fixes within 300 m of the first
  and last fix, keeping the arrays equal length.
- A chunk may hold zero GPS fixes. IMU and GPS arrays within one block are equal length.

**`drive.json`** is SPEC §14.1, plus `status: "on_phone"` while it is only on the phone, and sync-tap markers carry
`phase` (`start`/`stop`) and `peak_abs_a_mps2`. **ADDED** optional fields: `"simulated": true` on synthetic drives (with
`"provenance": "SIMULATED"`, `"source": "synthetic"`), `"start_on_route": bool`, and `"imu_interval_ms_median"`.
**ADDED (2026-12-18, owner: tell my drives from a teammate's):** the phone writes `"stage": "survey" | "map" | "warn"`
(Start option, default `survey`) and `"device_name": string | null` (the phone name from Settings, `web/src/lib/device.ts`)
right after `device_id`. Both optional: an old drive without them reads as `stage = "survey"` if it has
`passenger_labels`, else `"map"`, and `device_name = null`. A passenger label may carry its own `lat`/`lon` (only when
the page had a fix); the phone's privacy trim also removes a label position within `privacy_trim_m` of the first or last
fix. Logged in, the phone sends `Authorization: Bearer <token>` instead of `x-sba-passcode` on uploads (never to a
presigned URL on another origin) and uploads each drive automatically after Stop (`autoUploadOnStop` in
`web/src/lib/uploader.ts`; offline it waits for the `online` event).

## 2. Exported drive: `<drive_id>.sba.zip` **ADDED**
The phone's **Export drive** and `make import-drive ZIP=…` share this layout: the `raw/<drive_id>/` files at the zip
root, no folders.
```
drive.json
chunk-00000.json.gz
chunk-00001.json.gz
...
```
`import-drive` validates `drive.json` (schema, ULID-shaped `drive_id`), checks chunk `seq` continuity against
`n_chunks`, writes the files under `raw/<drive_id>/` through the Storage port, and puts the Drive item with status
`uploaded`. **The Drive item never holds `client_log`, `passenger_labels`, `live_events` or `clock_pairs`** (they grow
with the drive and would pass DynamoDB's 400 KB item limit): they stay in raw `drive.json`, and the item carries
`counts` = `{n_labels: {breaker, pothole, road_good, road_bad}, n_live_events, has_labels}` for the list instead
(`sba/core/drives.py item_fields`; `PUT /v1/drives/{id}` does the same). Re-importing the same zip is a no-op (same keys, same bytes).

Sensor Logger exports go through `make import-sensorlogger ZIP=…`, which writes the same layout with
`"source": "sensor_logger"`.

## 3. Processed drive (`derived/<drive_id>/`)
- `track.json`: `{"schema":"sba.track/1","drive_id","rate_hz","profile":"hi"|"lo","level":0|1,"orient_ok",
  "mount_moved","imu_rate_hz_measured","t0_epoch_ms","fixes":[[t_epoch_ms, lat, lon, acc_m, speed_mps, heading_deg,
  gps_ok, seg_break_before]]}` (1 Hz fixes after clock mapping; `speed_mps` and `heading_deg` filled in per SPEC §8.3).
  The detector also returns `clock`, `orientation`, `n_segments`, `warnings`, `provenance`, `detector_version` and
  `params_hash` in `track.json`.
- `imu50.npz`: SPEC §14.3 columns (`t_ms` epoch, `a_v_hp`, `a_v_lf`, `w_yaw`, `speed_mps`, `dvdt_mps2`, `lat`, `lon`,
  `heading_deg`, `mask` bits: 1 gps_ok, 2 orient_ok, 4 turn, 8 braking, 16 slow, 32 interp, 64 segment_break).
- `detections.json`: a list of SPEC §14.4 records (Tier 1 fields only; `snapped_*`, `seg_id`, `chainage_m` null).
  `class` ∈ `breaker` | `bump_unknown` | `bump` (level 0) | `rumble` | `rough_stretch`. Only `breaker`,
  `bump_unknown` and `bump` can become hazards, and only with `gps_ok`.

## 4. Store items (SQLite table `items(pk, sk, data)`; STACK-LOCAL §4.2)
- Hazard `CELL#<gh6>` / `HZ#<id>`: SPEC §14.6 Tier 1 shape. **ADDED:** `members`: list of
  `{"det_id","drive_id","lat","lon","heading_deg","class","t_ms"}` (positions for the median; Tier 1 has no chainage).
  `s`, `t_last`, `half_life_d`, `state`, `ever_confirmed`, `n_hit`, `n_clean`, `n_neutral`, `severity` as SPEC §11.7.
- Pass `HZ#<id>` / `PASS#<drive_id>#<seq:03>`: SPEC §14.5 Tier 1 shape (`s_before`, `s_after`, no `w`/`llr`).
- Drive `DRIVE#<id>` / `META`: the drive.json plus `status` and `summary`. **ADDED:** `listing` `{km, n_detections}`
  (server field, written by merge; §14).
- Run `RUN#<run_id>` / `META`: `{"run_id","drive_id","status","steps":[{"name","status","ms","summary"}]}`.
- Region `REGION#blr` / `CELL#<gh6>`: `{}`.

**Hazard IDs are deterministic** (**ADDED**): `hz_<gh6>_<ulid>`, where the ULID's 48-bit time is the creating
detection's `t_ms` and its 80 random bits are the first 10 bytes of `sha256(det_id)`. A rebuild therefore gives the
same IDs whatever the processing order.

## 5. Pack (`pub/packs/blr/latest.json`, served at `/packs/blr/latest.json`)
SPEC §14.7 Tier 1 shape:
```json
{"schema": "sba.pack/1", "version": "<generated_at>-<sha8>", "params_version": "p1-default",
 "generated_at": "2026-12-18T01:02:03Z", "provenance": "real" ,
 "thresholds": {"speak": 1.5, "chime": 0.5},
 "hazards": [{"id": "hz_...", "t": "breaker", "lat": 12.97, "lon": 77.59, "hd": 184,
              "sev": 2, "v": 15, "s": 2.0, "tl": 1797620000000, "H": 120, "ec": true, "n": 2,
              "st": "confirmed"}],
 "coverage": []}
```
- `v` is null when no number may be spoken. `st` (**ADDED**) is the state at build time, for display only; the phone
  recomputes it from `s`, `tl`, `H`, `ec` and its own clock (SPEC §10.8).
- `provenance` (**ADDED**) is `SIMULATED` if any hazard came from a simulated drive; the UI then shows SIMULATED.
- Retired hazards are left out.

## 6. Voice manifest (`pub/voice/manifest.json`, served at `/voice/manifest.json`)
STACK-LOCAL §3.3: `{"schema":"sba.voice/1","engine":"polly-neural"|"macos-say","clips":[{"id","language","text",
"voice","engine","duration_ms","bytes","sha256","file","mime"}]}`. **Clip IDs (ADDED):**
`a_<d>_<s>` (group A), `b_<s>`, `d_<name>` (`warnings_on`, `no_data`, `gps_weak`, `gps_back`, `pack_old`,
`rec_started`, `rec_saved`), `e_<d>`, `f_<s>`, `f_slow`, `g_<d>`, `g_ahead`; English ids carry no language prefix, the
file is `voice/en-IN/<id>.mp3`. Until clips exist the phone falls back to browser speech synthesis with the same text,
labelled "placeholder voice".

## 7. The "ahead" test vectors (`tests/vectors/ahead.json`)
```json
{"cases": [{"name": "...", "car": {"lat":..,"lon":..,"course_deg":..,"speed_mps":..},
            "hazard": {"lat":..,"lon":..,"hd":..,"state":"confirmed"},
            "expect": {"ahead": true, "along_m": 120.0, "cross_m": 3.0}}]}
```
`along_m`/`cross_m` are checked to ±0.5 m, only when `ahead` is true. Python (`sba/core/ahead.py`) and TypeScript
(`web/src/lib/ahead.ts`) both run every case. Distances use a local equirectangular projection around the car
(R = 6371008.8 m), which is exact enough within 350 m.

## 8. API
Exactly STACK-LOCAL §7, plus §14 (login, drives list/detail, `/v1/packs`) and §15 (`POST /v1/route`). The local server also serves the public namespace as static files at `/packs/*` and
`/voice/*` (**ADDED**), so Vite can proxy `/v1`, `/packs` and `/voice` to one place.

## 9. Committed test drives for `make prove` **ADDED**
Until `freeze-fixture` exists, a labelled drive is committed as `data/drives/<id>/` holding the export layout (§2:
`drive.json` + `chunk-*.json.gz`) plus `labels.csv` (SPEC §14.8) and optional `sync.json`. STACK-LOCAL §2 names
Parquet (`imu.parquet`, `gps.parquet`); if `freeze-fixture` moves to Parquet, `sba/eval/prove.py` must read it in the
same commit. `data/expected.json` is the `headline` block of `results/prove/metrics.json`, written by the owner, never by
a tool. Only `breaker` detections are scored; matches to `other`/`rumble`/`seen_not_crossed` labels are counted
separately, never as false alarms.

## 10. Sync (`sync.json`) and the video clock **ADDED**
Written by `make sync DRIVE=… VIDEO=…` (`tools/sync_drive.py`, method SPEC §13.3 in `sba/eval/sync.py`) or by the label
page (`[`/`]` nudge, `t` align). It lives beside the labels: `data/drives/<id>/sync.json` once the drive is frozen there,
else `$SBA_DATA_DIR/labels/<id>/sync.json` (local, never committed).
```json
{"offset_s": -37.243, "drift_ppm": 507.25, "method": "xcorr", "peak_ratio": 15.36,
 "t_zero": "first_imu_sample", "mono0_ms": 1259.348,
 "end_peak_ratio": 12.6, "drift_measured_ppm": 507.25, "echo_ratio": 1.37, "tap_video_s": 47.58, "tap_drive_s": 10.36,
 "video": "lap3.mp4", "created_at": "2026-12-18T09:12:00Z"}
```
- **Meaning:** `t_drive_s = offset_s + t_video_s × (1 + drift_ppm × 1e-6)`, where `t_drive_s` is seconds of **wall
  time** since the drive's **first IMU sample** (`e0 = clock.to_epoch(mono0_ms)`, after chunk assembly) and `t_video_s`
  is the video's own time (`video.currentTime`; the ffmpeg extraction pads late-starting audio so the two match). A
  negative offset means the video started first.
- **To epoch ms:** `t_ms = e0 + 1000 × t_drive_s`. `e0` and every IMU-time conversion use the detector's own
  piecewise clock fit (and the same `started_at` fallback), so labels and detections share one clock
  (`sba/eval/labels.py` `Timebase`). Wall time, not the phone's monotonic clock, because the dashcam keeps running while
  iOS suspends the page (changed by the second overnight review; a mono axis put labels after a pause late by the
  pause).
- The first four keys are SPEC §14.8. `method: "manual"` has `peak_ratio: null` (and `from_xcorr_offset_s` when it
  replaced an xcorr sync). `drift_ppm` is 0 unless the start and stop taps disagree by more than 100 ms (SPEC §13.3);
  `drift_measured_ppm` keeps the measured value either way. Only the file name of the video is stored, never its path.
- Whenever sync.json changes (tool or page), `t_ms` in an existing `labels.csv` is recomputed from `t_video_s`.

## 11. Label routes (laptop only) **ADDED**
Appended to `sba/api/routes.py`; implemented in `sba/api/label.py` (imported lazily, as `sba/eval` is not in the Lambda
zip). With `SBA_STORAGE` ≠ `local` they answer 404 `laptop_only`. 🔒 = `x-sba-passcode`.

| route | answer |
|---|---|
| `GET /v1/label/drives` | `{"drives": [{drive_id, status, started_at, source, provenance, simulated, frozen, processed, has_sync, sync_method, n_labels, labels_in}]}`: every Drive item in the store plus every `data/drives/<id>/` |
| `GET /v1/label/{id}/trace` | `{drive_id, from, source: "imu50"\|"raw", signal, rate_hz: 25, t0_s: 0, duration_s, provenance, simulated, t_zero, a: [], speed_kmh: [], path: [[t_s, lat, lon]], markers: [{type: "sync_tap", phase, t_s}]}`. `a[i]` is the max of \|a_v_hp\| (from `derived/<id>/imu50.npz`) or of \|a\| with each axis high-passed (raw chunks, not processed yet) over the 40 ms bin starting at `i / 25` s of drive time; null = no data. |
| `GET /v1/label/{id}/labels` | `{drive_id, frozen, path, rows: [labels.csv rows], sync: sync.json \| null}` |
| `PUT /v1/label/{id}/labels` 🔒 | body `{"pass_dir": "fwd"\|"rev", "rows": [{t_video_s, class, rating, catalog_id, labeller, note}]}` replaces the drive's `labels.csv` (SPEC §14.8 columns, sorted by `t_video_s`, `t_ms` computed by the server from sync.json; empty without one, with a `warning` in the answer: `make prove` skips rows without `t_ms`). |
| `PUT /v1/label/{id}/sync` 🔒 | body `{"offset_s", "drift_ppm"?}` writes a manual sync.json and re-times labels.csv; answers `{sync, labels_retimed}` |

**Blind (SPEC §13.2):** none of these routes reads or returns detections, hazards, passes, the drive `summary` or the
passenger-pad labels; a test checks the payloads. The video never reaches the API: the page plays a local file.

## 12. Freezing **ADDED**
- `make freeze-params [PARAMS=tuned.json] [VERSION=p2-frozen]` (`tools/freeze_params.py`): writes
  `sba/params/frozen.json` (only `params_version` changed), refuses to overwrite it without `--force`, prints the
  `params_hash` exactly as `sba.config.load_params` computes it and the line to paste into `docs/LEARNINGS.md`. It never
  writes LEARNINGS. Tools use it only once `.env` has `SBA_PARAMS=sba/params/frozen.json`.
- `make freeze-fixture DRIVE=…` (`tools/freeze_fixture.py`): `raw/<id>/` from the local store → `data/drives/<id>/`
  (§9 layout), cropped to `data/route/route_polygon.geojson` (one Polygon, GeoJSON `[lon, lat]`; geojson.io's
  FeatureCollection is accepted). Fixes outside get `lat`, `lon`, `speed_mps`, `heading_deg` = null; time, accuracy and
  the IMU are kept; arrays keep their length. `drive.json` loses the store fields (`status`, `summary`, …) and gains
  `fixture: {cropped_to, fixes_kept, fixes_nulled}`. Refuses: no polygon, a SIMULATED/non-real drive, a crop that keeps no
  fix. A re-freeze needs `--force` and never touches `labels.csv`/`sync.json`; labels or a sync made before the
  freeze (in `$SBA_DATA_DIR/labels/<id>/`) are copied in when the target has none. `tests/unit/test_freeze_fixture.py`
  checks every committed `data/drives/*/chunk-*.json.gz` against the polygon (and fails if chunks are committed
  without one).

## 13. Dev/test split (`data/split.json`) and `make tune` **ADDED**
```json
{"dev": ["<drive_id>", "..."], "test": ["<drive_id>", "..."], "written_at": "2026-12-18T06:55:00+05:30",
 "note": "D1 = first 2 laps each way"}
```
- **The owner writes it by hand; no tool writes it.** The dated LEARNINGS line written before the first lap (SPEC
  §13.1) stays the record of the split; this file is its machine-readable copy. `data/split.example.json` is the empty
  template. Loader: `sba/eval/split.py` (refuses a missing file, non-list fields, a drive listed twice, a drive in both
  lists).
- `make tune [GRID=grid.json] [OUT=report.json]` (`tools/tune.py`) opens only the `dev` drives, by id (it never lists
  the drives directory, so a test lap is never read): `data/drives/<id>/` (§9), else the local raw store with labels in
  `$SBA_DATA_DIR/labels/<id>/`. It refuses a SIMULATED/non-real drive, a `--drive` that is in `test` or not in the split,
  and a dev drive with no timed labels; it skips `mount_moved` and < 25 Hz drives as `make prove` does.
- Grid: `{"section.key": [numbers]}`; each key must exist in the params. Default `events.k_sigma` {3.0, 3.5, 4.0, 5.0} ×
  `events.T_min_mps2` {1.0, 1.2, 1.5} × `masks.brake_hf_min_frac` {0.0 = braking rule off, 0.15, 0.30}. The params in
  use are always one row (`*`). Each row runs `detect_drive` on a deep copy; scored with §9's rule at ±1.0 s (breaker
  precision, recall, k/n, Wilson 95%, F1, matches on other/rumble/seen_not_crossed). Sort: precision ≥ 0.75 (SPEC
  §13.5) first by recall, then the rest by F1.
- Severity (params in use): per matched breaker pass, `q` and grade from `sba/core/severity/table.py` vs the labels'
  spoken `rating`, as a 3 × 3 count table, plus a **suggested** (c2, c3) cut pair from an exhaustive search over the
  observed q (expressed as `severity.J_star` = c2, `grade2_mult` 1.0, `grade3_mult` = c3/c2).
- Output: stdout only, every block labelled "DEV DRIVES ONLY — tuning, not a reported number". `--out FILE` also writes
  the JSON report there. It never writes params: the owner copies the chosen values into a tuned file and runs
  `make freeze-params PARAMS=tuned.json`.

## 14. Login, past drives and packs through the API **ADDED** (2026-12-18, owner: one shared login, filter past drives, tell my drives from a teammate's)
Implemented in `sba/api/auth.py` (login + tokens), `sba/core/drives.py` (pure list/detail shapes) and `sba/api/routes.py`;
the same handlers run on the local FastAPI and on the AWS api Lambda.

**Login.** `POST /v1/auth/login` body `{"username","password"}` → `200 {"token","user","role","expires_at_ms"}` (`user` =
the username string, `role` = `"admin"` | `"user"`) | `401 {"error":{"code":"bad_login"}}` | `503 auth_not_configured`.
**Two kinds of login (CHANGED 2026-12-19, owner: one view to show people, one for the admin):** `admin` = every page and
the drives API, as before; `user` = the polished app only (Home with Live map, Warn, Road map; the web sends every other
page to Home). Credentials: AWS = SSM SecureString `/sba/login` (env `SBA_LOGIN_PARAM`), JSON
`{"users": [{"username","password","role"}, ...]}`; the old single `{"username","password"}` is still accepted and is
one admin. A value that is not one of those shapes, has an empty name/password or an unknown role answers 503. Laptop =
`SBA_LOGIN_USERS` (the same JSON), else admin `SBA_LOGIN_USER` / `SBA_LOGIN_PASS` (default `admin123` / `admin123`) plus
user `user123` / `user123`, local dev only. Inside Lambda there is no default: a missing parameter answers 503. Never in
web code. Every account's username and password are compared in constant time (all accounts, no early exit).

**Token.** `base64url(JSON {"u": user, "exp": epoch_ms, "r": role}) + "." + base64url(HMAC-SHA256(secret, <first segment as sent>))`,
no `=` padding, 30-day expiry (`expires_at_ms` = `exp`). Secret: AWS = SSM SecureString `/sba/auth-secret`
(`SBA_AUTH_SECRET_PARAM`); laptop = `SBA_AUTH_SECRET`, else random per process (tokens die with the API process).
Signature compare is constant time; any malformed, tampered or expired token is simply "not valid" (401, never 500).
A token without `r` (issued before roles) is an admin's, so existing sessions keep working; an `r` that is not `admin` or
`user` makes the token not valid. The web keeps `role` with the token (`sba.auth.v1`; missing = admin).

**Who may call what.**
- `GET /v1/drives`, `GET /v1/drives/{id}`: an **admin's** `Authorization: Bearer <token>` **or** the write passcode
  (`x-sba-passcode`). The passcode is accepted because older phone builds poll `GET /v1/drives/{id}` with it during
  upload; it is a write-capable secret, so it is never weaker than the token. A valid `user` token → `403 admin_only`;
  no credential → `401 auth_required`. The uploader treats a JSON 403 on its status poll as "uploaded" (the drive is in;
  the user login just cannot watch it process).
- Writes (`PUT /v1/drives/{id}`, chunk url, `_blob` PUT, complete, label PUTs): any valid Bearer token (admin or user: a
  user's Live map drive uploads like an admin's) **or** the passcode.
  With no passcode configured, a token still works and nothing else does.
- Health, config, hazards, runs, eval, packs: public as before. Local CORS allows the `authorization` header.

**Road map (`/roadmap`, both logins; web only, no new API).** The published pack's hazards with `t === "breaker"`, state
recomputed on the phone (§5): confirmed = solid, unconfirmed / fading = "possible" (lighter); candidates left out as on
`/map` and in the warner. North-up, fitted to all of them; tap one → state, severity, last seen (`tl`).

**drive.json `stage` / `device_name`** (shape in §1): stored and kept by every writer (`PUT /v1/drives/{id}`,
`tools/import_drive.py`, the Drive item in SQLite/DynamoDB, the raw `drive.json`). Unknown values are kept as sent and
normalised only when read: `stage` not in survey|map|warn → the legacy rule (`"survey"` if `passenger_labels` is
non-empty, else `"map"`), `device_name` not a non-empty string → null. `tools/import_sensorlogger.py` writes neither, so
its drives read as `map` / null.

**`GET /v1/drives?device_id=&stage=&limit=100`** → `{"drives": [summary], "devices": [{"device_id","device_name","n_drives"}]}`,
newest `started_at` first; `limit` 1..1000 (default 100); bad `stage` or `limit` → 400. `devices` covers every drive
(not only the filtered ones), `device_name` = the newest non-null name that device used. Summary:
`{drive_id, device_id, device_name, stage, vehicle, mount, started_at, ended_at, minutes, km, n_labels: {breaker,
pothole, road_good, road_bad}, n_live_events, n_detections: {breaker, bump_unknown, rough_stretch, rumble, bump} | null,
status, simulated}`.
- `vehicle` = `drive.json.vehicle.class` (e.g. `"car"`); `minutes` = (ended_at − started_at) / 60000, 2 decimals.
- `status`: Drive item `uploading|uploaded|processing|failed` as is, `done` → `"processed"`.
- `km` and `n_detections` come from the Drive item's server field `listing` `{km, n_detections}`, written by the merge
  step (`km` = haversine path length over the accepted fixes of `track.json`). Drives processed before that change get
  it filled once from `derived/` on the first list/detail read and cached. Unprocessed drives: both null.
- `n_live_events` = length of `drive.json.live_events` when the phone writes that list, else the number of `client_log`
  entries with `type: "live_event"` (what `livesession.ts` logs today).
- `simulated` = `simulated: true` or a provenance other than `real`.
- The list is built from the Drive items alone (one store scan; no per-drive file read once `listing` is cached).

**`GET /v1/drives/{id}`** → `{"drive": <summary>, "track": [[t_s, lat, lon, speed_kmh]], "labels": [{t_s, type, lat,
lon}], "live_events": [{t_s, kind, grade, notable, lat, lon, hit_len_m, hf_frac}], "detections": [{t_s, class, lat, lon, jolt_peak, hit_len_m, hf_frac}]}`
**plus the legacy top-level fields** `drive_id, status (raw: "done"), run_id, error, provenance, quality, summary` that the
phone's uploader polls. 404 for an unknown id.
- `t_s` = seconds since the drive's `started_at` (epoch ms; the first fix when it is missing), 2 decimals, for all four
  arrays.
- `track`: `derived/<id>/track.json` fixes; before processing, the raw chunks' GPS **only with `?track=raw`** (the
  drive-detail page sends it; the uploader's status poll does not, so it never reads every chunk; without it the track
  of an unprocessed drive is `[]`). Fixes without lat/lon dropped;
  `speed_kmh` = speed_mps × 3.6 (null when unknown); evenly decimated by index to ≤ 2000 points, first and last kept.
- `labels`: every `passenger_labels` entry (all types, incl. `road_end`/`rating`); `live_events` as in the list.
  Their `t_mono_ms` goes to epoch through the drive's piecewise clock fit (`fit_clock(clock_pairs)`); the log entry's
  own `t_epoch_ms` is only a fallback (it is when it was logged). No clock pairs and no epoch time → `t_s` null.
  A stored lat/lon is used as is; otherwise the nearest fix (full-rate, before decimation) within 3 s, else null.
- `detections`: `derived/<id>/detections.json` (`t_ms` epoch); `jolt_peak`, `hit_len_m`, `hf_frac` = the same-named `features` (null if absent; live events carry the same two, and `notable` is null on drives recorded before the phone set it; ADDED 2026-12-19 so the page can show only the breaker-rule events).

**Packs through the API.** `GET /v1/packs/<path>` and `GET /v1/voice/<path>` return the public files
(`pub/packs/…`, `pub/voice/…` through the Storage port: the public bucket on AWS, `$SBA_DATA_DIR/public` locally), no
auth, content type from the extension (`.m4a` = `audio/mp4`), `cache-control: no-cache` on `latest.json` and
`manifest.json`; missing or a bad key (`..`) → 404. With no CloudFront on this account, the Amplify host rewrites
`/packs/<*>` → `<api>/v1/packs/<*>` and `/voice/<*>` → `<api>/v1/voice/<*>`, ahead of the SPA rule
(`infra/amplify-rules.json`, applied by `tools/amplify_deploy.sh`).

## 15. Navigate: `POST /v1/route` **ADDED** (2026-12-19, owner: pick a source and a destination, show the best road by quality; simulated data is fine)
Implemented in `sba/api/routes.py` (`plan_route`), `sba/core/navigate.py` (pure scoring), `sba/sim/road_quality.py`
(SIMULATED quality field) and the RouteProvider port (`sba/ports.py`; adapters `sba/adapters/local/fake_routes.py`,
`sba/adapters/aws/location_routes.py`, picked by `SBA_ROUTES` in `sba/config.py`). Page: `web/src/pages/navigate.tsx`.

**Request.** `POST /v1/route` with `Authorization: Bearer <token>` (any logged-in role, admin or user, or the write passcode:
each call can cost an Amazon Location request) and body `{"from": {"lat", "lon"}, "to": {"lat", "lon"}}`.
Errors: `401 auth_required`; `400 bad_json | bad_point | too_close` (< 50 m) `| too_far` (> 60 km straight line, a demo
guard); `404 no_route`; `429 rate_limited` (`{"error": {"code", "message", "retry_after_s"}}` + a `retry-after` header);
`502 routes_unavailable` (Amazon Location failed); `503 routes_not_configured`.

**Cost cap** (design limits, not measurements; in memory, per process = per warm Lambda instance, so N warm instances
allow N times this): (1) a client may make **60 calls per hour** (sliding window; every call after auth and validation
counts, cache hits included), keyed by the Bearer token when one is valid, else by the client IP (`x-sba-client-ip`,
which `lambda_http` sets from API Gateway's `requestContext.http.sourceIp` and `local_server` from the connection,
dropping any client-sent value); over that: 429. (2) The provider's answer is cached **10 min**, keyed on the provider
and `from`/`to` each rounded to a ~50 m cell (≤ 500 entries); a hit is scored afresh against the current pack and
drive coverage, the reply echoes the request's own `from`/`to` and says `routes_cached: true`.

**Routes.** Up to 3 (1 + `MaxAlternatives=2`). `SBA_ROUTES=aws`: Amazon Location Routes v2 `CalculateRoutes` (Car,
`LegGeometryFormat=Simple`, positions `[lon, lat]`; distance/duration from `Routes[].Summary`, else the legs'
`VehicleLegDetails.Summary.Overview`; `via` from `MajorRoadLabels`). Unset/`local`: the SIMULATED local provider: a
processed drive's own `track.json` path (accepted fixes only) when it passes within 300 m of `from` and later within
300 m of `to`, plus synthetic arcs bowed sideways. Every local route's duration = its length / one SIMULATED speed
(18 km/h), recorded or synthetic alike, so the fake never favours a route for how it was made.

**Scoring (per route).**
- `mapped_frac`: the share of the route's 50 m steps whose midpoint is within 30 m of a recorded drive track: the
  accepted fixes (`len < 7 or fix[6]`) of every `derived/<id>/track.json`, read through the storage port, joined into
  segments (never across a rejected fix, `seg_break_before` or a gap > 100 m) and rasterised every 5 m into a 30 m cell
  grid. The grid is built once per process and extended with new drives at most every 10 min. Breakers exist only
  where drives went, so a road nobody drove has no breaker data, not zero breakers.
- `breakers`: entries of the published pack (`pub/packs/<region>/latest.json`, §5, the file the app serves) with
  `t == "breaker"`, within 20 m of the polyline, with `hd` within 45° of the route's bearing at the closest point, and
  whose closest point on the route is on the driven part (within 30 m of a track); each id once; never extrapolated
  to the undriven part. They are real or SIMULATED as the pack's `provenance` says (`breakers_source`). No pack → 0.
  `positions` = `[{id, lat, lon, at_km, state, off_m}]` by `at_km`; `scored` = `mapped_frac >= 0.5`.
- `quality_mean`, `poor_km`, `poor_stretches`: **SIMULATED** (`sba/sim/road_quality.py`): a deterministic synthetic
  0-10 field (seeded value noise on 100/400/1600 m grids + four demo bad patches), sampled at the midpoint of every 50 m
  step; `quality_mean` length-weighted; a step under 4.0 is poor.
- `base_score = duration_min + 3.0 × poor_km`; `score = base_score + 1.0 × breakers` for a route at least half driven
  (`ranked_by: "time+quality+breakers"`), else `score = base_score` (`ranked_by: "time+quality"`). Minutes, lower is
  better; the weights, 30 m and 0.5 are design choices, not measurements.
- `recommended` (exactly one): the driven route with the lowest `score` (tie → shorter duration). A less-than-half-driven
  route is recommended instead only if its `base_score` is below the `base_score` of **every** driven route, so it never
  wins on a breaker count it does not have. With no driven route at all, the lowest `base_score` wins.

**Reply.** `200 {"from", "to", "quality_source": "SIMULATED", "routes_source": "amazon-location" | "SIMULATED",
"routes_cached", "breakers_source": {"pack_version", "provenance": "real" | "SIMULATED" | null, "simulated",
"n_breakers_in_pack"}, "coverage": {"n_drives", "driven_near_m", "mapped_min_frac", "error"}, "scoring": {"formula",
"w_breaker_min", "w_poor_km_min", "poor_below", "sample_m", "breaker_near_m", "heading_tol_deg", "mapped_min_frac"},
"routes": [{"id": "A", "label": "Route A", "via", "geometry": "amazon-location" | "recorded-drive" | "SIMULATED",
"drive_id", "distance_km", "duration_min", "mapped_frac", "breakers": {"count", "positions", "scored"},
"quality_mean", "poor_km", "poor_stretches": [[[lon, lat]]], "base_score", "score", "ranked_by", "polyline":
[[lon, lat]] (≤ 2000 points, evenly decimated; scoring uses all), "recommended"}]}`.
The page tags every quality value "Simulated road quality", the routes too when `routes_source` is `SIMULATED`, and the
breakers "Simulated speed breakers" when the pack's provenance is `SIMULATED`. Each card says "Speed breakers: N (P% of
this road driven)" or "Not driven yet: no breaker data", and the one-line reason never claims fewer breakers for a
route whose breakers were not scored.

## 16. ML side score `ml_p` and `GET /v1/metrics` **ADDED** (2026-12-20, owner: a small ML model and a metrics page)
**`ml_p`.** `sba/core/detect/run.py` adds `ml_p` (0..1, 4 decimals, or null when a feature or the model is missing) to
every detection: a logistic regression on `hit_len_m`, `hf_frac`, `jolt_peak`, `jolt_rms` and ln(speed)
(`sba/core/detect/ml.py`, weights in `sba/params/ml_model.json`, fitted by `results/ml-2026-12-20/fit_ml.py`). It never
changes `class`: the breaker rule stays the gate for the map, the pack and the warner. `GET /v1/drives/{id}` returns it
on each `detections` entry (computed from the stored features for drives processed before it existed), and hazard
`members` carry it (null for members merged before). Each detection (and each `GET /v1/drives/{id}` `detections`
entry and hazard member) also carries `ml_version` = the `version` of the `ml_model.json` that made its `ml_p` (null when
`ml_p` is null), because `detector_version` / `params_hash` do not cover the model file: after a refit, old and new
values can be told apart.

**`GET /v1/metrics`** (any login, as `POST /v1/route`: a user or admin Bearer token, or the write passcode; else 401) →
`{"drives": {drives, drives_processed, drives_failed, km, km_missing, hours}, "simulated_drives": <same shape>,
"pipeline_runs": {succeeded, failed, running, other, total}, "map": {breakers, breakers_all, breakers_by_state, hazards, pack_version,
provenance, generated_at, as_of_ms} | null, "evaluation": <ml_model.json "evaluation"> + {model_version, trained_on, created} | null,
"sources": {...}}`.
- Real drives only in `drives`; provenance other than `real` (or `simulated: true`) goes to `simulated_drives`.
- `km` = sum of the Drive items' `listing.km` over processed drives. A processed drive with no `listing` yet gets it
  filled from `derived/` once and cached, as on `GET /v1/drives` (at most 25 per call). This cache write also happens on a user-role GET (unlike `GET /v1/drives`, which is admin-only):
  it only stores the km derived from the drive's own track, is idempotent, and is what keeps the user page's km whole; any still without a km (no
  `listing`, or fewer than two accepted GPS fixes) count in
  `km_missing`. `hours` = sum of (ended_at − started_at) over drives with both.
- `pipeline_runs` = the stored Run items (`RUN#…`) by `status` (SUCCEEDED; FAILED/TIMED_OUT/ABORTED = failed;
  RUNNING); the workflow API is never called.
- `map` = the published `pub/packs/<region>/latest.json`: `breakers` = hazards with `t == "breaker"` whose state at
  request time is confirmed, unconfirmed or fading (what the Road map shows): recomputed from the pack's (s, tl, H, ec)
  with decay and the pack `thresholds`, as web `trust.ts` `stateAt`, so the count follows the Road map as the pack ages
  (`?now=<epoch ms>` overrides the clock; a hazard without s/tl uses its build-time `st`). `breakers_by_state` = those
  states, `as_of_ms` = the time used, `breakers_all` = every pack breaker; null without a pack.
- `evaluation` = leave-one-drive-out on the 4 labelled drives, rule vs ML model, MAIN (>= 20 km/h) and ALL counts,
  precision/recall/F1 and MAIN false alarms per km (results/ml-2026-12-20/RESULTS.md). Optional `gbt` arm (same shape):
  gradient-boosted trees evaluated offline only, not run in the pipeline.
- Web: `/metrics` (both logins, linked from both Homes).

## 17. Crash alert **ADDED** (2026-12-20)
`POST /v1/alerts` (any login: `Authorization: Bearer <token>`), body = the crash screen's `AlertBody`
(`kind, t_epoch_ms, lat, lon, speed_kmh, peak_g, reasons`), at most 4096 bytes → `201 {"alert_id","stored":true,"notified":[]}`
| `401 auth_required` | `400 bad_alert` (lat/lon out of range) | `413 too_large`. Stored as `derived/alerts/<UTC day>/<alert_id>.json`
in the private bucket with the user and the receive time. Nobody is notified yet (no SMS, email or contacts); `notified` stays empty.
Implemented in `sba/api/routes.py` (`post_alert`); the web app sends it from `web/src/lib/crashsession.ts` with the login token.
