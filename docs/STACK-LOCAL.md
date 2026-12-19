# Speed-Breaker Ahead: local tech stack and architecture

Status: v3, Dec 17, 23:00 IST: tagged by **build tier** (SPEC.md, "Build tiers"). This file says **how** the product in
`docs/SPEC.md` is built and run on one laptop and one phone, with **no AWS account**. Every piece sits behind an interface whose AWS twin is described in
`docs/AWS-MIGRATION.md`, so moving to AWS swaps adapters and never touches the maths. UNVERIFIED marks a fact that was
not checked at the source.

The shapes shared between components (chunk header, the `.sba.zip` export, store items, the pack, clip IDs) are pinned
in `docs/CONTRACTS.md` (added by the overnight build).

---

## 0. Design rules (they decide everything below)
1. **One codebase, two backends.** The domain logic (detector, clustering, trust, advised speed, the "ahead" test) is
   plain Python with no I/O. It reaches the outside only through **ports** (§5): **three in Tier 1** (Storage,
   HazardStore, Workflow); MapMatcher and Routes join in Tier 2, Geofence in Tier 3, and a TTS port only if the Tier 2
   voice state machine is built. Local adapters run on the laptop;
   AWS adapters run in Lambda and Step Functions. An environment variable switches **each port on its own**, so the
   migration moves one adapter at a time and is never a big-bang cutover.
2. **The pipeline is defined once.** The ordered list of steps lives in `sba/pipeline/definition.py` (`STEPS`). The
   local runner executes that list in-process. The AWS CDK writes the same chain out by hand (in Tier 1: Detect → Merge
   → Publish → Finish, plus MarkFailed; no generator), and one pytest asserts its Task names equal `STEPS`, so a step
   added locally and forgotten on AWS fails a test.
3. **Every step is `handler(event: dict, ports) -> dict` and passes storage keys, never bulk data.** Arrays of samples
   never travel between steps (Step Functions caps state payloads at 256 KiB, UNVERIFIED).
4. **Trust is derived, never accumulated** (SPEC §10.4). Pass records are the source of truth; trust is a fold over them.
   Retries and duplicate uploads can't double-count. The canonical result is a deterministic **rebuild**.
5. **Decay is computed at read time from an injected `now`.** No scheduled job is needed for correctness, and the phone
   applies the same formula offline.
6. **The warning needs no network and no map.** Only the cached pack, the cached clips and the phone's GPS.
7. **No LLM anywhere.** So there is no LLM to fail and no fallback to build.
8. **Anything simulated is labelled** (`provenance: SIMULATED`) in data, UI and outputs, and the evaluation code refuses
   it.

### 0.1 What each tier builds
| tier | code |
|---|---|
| **Tier 1** | recorder PWA and Export drive; `import-drive` and the Sensor Logger importer; detector levels 0/1 (fixed gravity); merge (distance + heading clustering, passes, count trust, severity table); pack; the Tier 1 warner (ahead, timing, Web Audio clip player, plain screen); desk demo; Map page (MapLibre + OSM tiles); the F10 safety lock; `make prove` with sync and a minimal label mode; `make clips-polly`; local adapters (files, SQLite, in-process runner); the API; AWS adapters (S3, DynamoDB, Step Functions); the uploader; the CDK (three stacks; the Detect → Merge → Publish → Finish chain); `push-drives`, `parity`, `publish-static`, `web-deploy`, `voice-aws` |
| **Tier 1b** | the night/fog warning screen (ring, digits, beeps, modes); GPS-weak and no-data states with the coverage list; the service worker; the simple Replay and its bundles; video export and blur; seed and `reset-demo`; README screenshots and the architecture diagram |
| **Tier 2** | the speed fit; log-odds trust; Replay counters, markers and tabs; the passes curve; route cards; Hindi clips; potholes (detector level 2); road quality; orientation correction; the OSM corridor and SnapToRoads; CRAWDAD; parked: the Hazard page, tape, the voice state machine. The Amazon Location base map is optional from Tier 1 |
| **Tier 3** | geofences and `/v1/ahead`; an offline base map; camera detection; Google Maps; CarPlay / Android Auto; Kannada |

---

## 1. Does the hackathon require a code structure?
**No.** Read on Dec 17 from the live event page and rules page: they prescribe **no code structure, language,
framework, folder layout, README format or IaC**.

**Hard rules from the event** (breaking one disqualifies or zeroes a feature):
| rule | where it lands in this repo |
|---|---|
| A **public repository** | this repo, set public before submitting |
| Repo **history must match the event dates** (Dec 17, 08:00 IST → Dec 20); no old project, "even if you rewrote it" | commit often from the first hour; never squash or rewrite; no project work dated before Dec 17, 08:00 IST |
| A **YouTube demo video under 3:00**, public or unlisted, checked signed out | `docs/video/` holds the script and shot list |
| A **short writeup**: the problem, the build, where AWS fits | `submission/answers.md` (the form has no server-side draft) |
| **AI coding tools used are listed in the writeup** | the "AI tools used" block in `submission/answers.md` (each tool and model, and what it did: design docs, code, tests, research), README last section, `CONTRIBUTIONS.md` |
| **Anything not written here needs a credit and a licence that allows use** | `THIRD_PARTY.md` (specified in §13: code, fonts, map data and attribution, datasets, standards and methods, statistics sources) + a README "Credits" section that mirrors it |
| **AWS must be used and shown in the video**; naming it in the writeup is not enough | AWS-MIGRATION.md §9 |
| Anything not shown in the video scores zero | SPEC §16 maps every feature to a beat |

**Our own bar** (not required, chosen because strong past entries had it):
- README in this order: one line + screenshot; the user and the moment; a 90-second judge route; 5+ real screenshots;
  architecture diagram; "Where AWS fits" table (service | job | why this one | file path | live or built-not-live); the
  hard part + **proof command** and its output; data sources and what is simulated; built / not built ("Built, not in
  the video"); run it yourself (plus Location key rotation only if M4 was built); credits; AI tools used and what the human
  decided.
- IaC in the repo (`infra/`, CDK).
- A one-command proof (`make prove`) that runs offline from committed data.
- `docs/LEARNINGS.md` (one dated line per decision or breakage) and `CONTRIBUTIONS.md` ("I decided / the AI did / I
  caught").
- A short, human-written `CLAUDE.md` for the coding agent (scope, folder ownership, "never deploy", "never invent
  numbers").
- A secrets scan of tree and history before the first push and before submitting.

---

## 2. Repository layout
Tags: no tag = Tier 1; **[1b]**, **[T2]**, **[T3]** = built only in that tier. A tagged file does not exist until its
tier starts (no empty stubs are needed, except where a test or import needs one, which is said).
```
speedbreaker-ahead/
├── README.md  LICENSE  THIRD_PARTY.md  CLAUDE.md  CONTRIBUTIONS.md
├── Makefile  pyproject.toml  uv.lock  .env.example  .gitignore  .gitleaks.toml
├── docs/
│   ├── SPEC.md  STACK-LOCAL.md  AWS-MIGRATION.md  PLAN.md  PRIOR-ART-COMPARISON.md  REVIEW.md
│   ├── LEARNINGS.md             one dated line per decision or breakage (params freeze hash goes here)
│   ├── evidence/                on-device test results, REDACTED smoke-test JSON, sensor-rate logs (small files)
│   ├── video/                   script, shot list, captions
│   └── img/                     README screenshots, architecture diagram [1b]
├── submission/answers.md
├── sba/                         Python 3.12 package
│   ├── core/                    PURE: numpy + scipy only, no I/O, no boto3, `now` always an argument
│   │   ├── model.py             dataclasses: Drive, Chunk, Detection, Hazard, Pass, Pack
│   │   ├── detect/              resample.py clocks.py orient.py (fixed gravity; tracking + remount [T2]) filters.py
│   │   │                        masks.py events.py features.py classify.py (levels 0/1; level 2 [T2])
│   │   ├── geo/                 enu.py geohash.py direction.py cluster.py (distance + heading)
│   │   │                        coverage.py [1b: driven-point list]   corridor.py nearest_edge.py [T2]
│   │   ├── trust/               passes.py fold.py count.py (SPEC §10.8)   logodds.py states.py [T2]
│   │   ├── severity/            table.py (SPEC §11.7)   fit.py advised.py comfort.py [T2]   tape.py [T2, parked]
│   │   ├── quality/             bins_rq.py route_cost.py [T2]
│   │   ├── ahead.py             the "ahead" test (mirrored in web/src/lib/ahead.ts, shared vectors)
│   │   └── pack.py              build the hazard pack (+ coverage [1b]) from hazards
│   ├── ports.py                 Tier 1: three Protocols (Storage, HazardStore, Workflow) (§5)
│   ├── adapters/
│   │   ├── local/               fs_storage.py sqlite_store.py inproc_workflow.py
│   │   │                        say_tts.py (fallback only)   corridor_matcher.py fixture_routes.py [T2]
│   │   │                        haversine_geofence.py [T3]
│   │   └── aws/                 s3_storage.py dynamo_store.py sfn_workflow.py
│   │                            location_matcher.py location_routes.py polly_tts.py (voice state machine) [T2]
│   │                            location_geofence.py [T3]
│   ├── pipeline/
│   │   ├── definition.py        THE ordered step list (read by the local runner; a test checks the CDK chain)
│   │   ├── steps.py             detect merge publish finish mark_failed   (Tier 2 adds snap, fit, trust as own steps)
│   │   └── rebuild.py           deterministic rebuild over all drives
│   ├── api/
│   │   ├── routes.py            framework-free handlers: request dict -> response dict
│   │   ├── local_server.py      FastAPI shell over routes.py (laptop only; not shipped to Lambda)
│   │   └── lambda_http.py       ~50-line API Gateway HTTP API (payload v2) shim over routes.py
│   ├── lambdas.py               one thin entry function per pipeline step
│   ├── eval/                    sync.py labels.py match.py metrics.py prove.py   replay_bundle.py [1b]
│   │                            curve.py crawdad.py [T2]
│   ├── sim/synth_drive.py       SIMULATED drives for tests only
│   ├── config.py                env parsing, adapter factory, Lambda combination guard
│   └── params/                  default.json (every DEFAULT, with "params_version"); frozen.json (written once
│                                after the dev drive, hash in LEARNINGS); inside the package so the Lambda zip has them
├── web/                         Vite + TypeScript + Preact, one PWA
│   ├── src/pages/               home (stages + past drives) login settings record (SURVEY) live (MAP) drive (WARN)
│   │                            drivedetail (/drives/:id) drives (on this phone) check map demo debug   label (minimal
│   │                            label mode; it becomes /replay?mode=label in 1b)   replay [1b]   hazard about [T2]
│   ├── src/lib/                 sensors gps recorder idb uploader pack ahead warner timing trust audio wakelock api
│   │                            sun (sunset calc) [1b]   mapstyle (OSM in Tier 1; Location [optional/T2])
│   ├── src/sw.ts                service worker (Workbox via vite-plugin-pwa) [1b]
│   └── public/                  icons (inline SVG, made by us); fonts/ (Inter, SIL OFL 1.1); the
│                                beep/tick/chime WAVs, all generated by tools/gen_audio.py (made by us)
├── infra/                       AWS CDK (Python): see AWS-MIGRATION.md §3
├── tools/                       import_sensorlogger.py freeze_fixture.py clips_polly.py (English clips via boto3,
│                                owner's profile) smoke_aws.py (redacted output) outputs_to_env.py gen_audio.py
│                                fetch_corridor.py pmtiles_extract.sh import_crawdad.py [T2]
├── data/                        committed, small, privacy-trimmed
│   ├── README.md                every file's source, date, licence and provenance
│   ├── route/route_polygon.geojson  the test-route polygon, drawn by hand around the loop; `freeze-fixture` crops to it
│   ├── roads/corridor.geojson   [T2] OSM ways for the demo loop (ODbL); `make bundle` copies it into the Lambda zip
│   ├── fixtures/sensorlogger-1min.zip   a real Sensor Logger export (GPS away from home or replaced), importer tests
│   ├── catalog.csv              physical hazards (+ tape measurements [T2, parked])
│   ├── expected.json            the regression gate for `make prove`
│   └── drives/<drive_id>/       drive.json imu.parquet gps.parquet labels.csv sync.json  (videos NOT in git)
│                                (overnight: until freeze-fixture exists, the export layout drive.json + chunk-*.json.gz;
│                                 CONTRACTS §9)
├── results/prove/               written by `make prove` (metrics.json report.md; replay/<drive>/ [1b]; *.png [T2])
└── tests/                       unit/ contract/ e2e/ vectors/ (JSON vectors run by pytest AND vitest)
```
- **Size budget:** the repo stays under 25 MB. Videos and raw chunks stay out of git. Committed drives are cropped to
  the route polygon (the corridor in Tier 2) and stored as Parquet (zstd), about 1 MB per 15-minute drive (estimate).
- **Dependencies, by where they run:**
  - `sba/core`, `pipeline`, `api/routes.py`, `lambdas.py`: **numpy, scipy** (and boto3 in AWS adapters, which the Lambda
    runtime already has). This is what ships to Lambda.
  - Laptop only: `fastapi`, `uvicorn` (local API); `pandas`, `pyarrow`, `matplotlib` (eval and plots, the `eval` extra);
    `pytest`, `hypothesis`, `moto` (tests); `aws-cdk-lib` + `constructs` (infra); `python-ulid`.
  - No shapely: the nearest-edge step is plain numpy over a few hundred corridor edges.
  - Web: `preact`, `vite`, `vite-plugin-pwa` (Workbox), `maplibre-gl`, `pmtiles` (Tier 2), `uplot` (1b), `ulid`, `vitest`,
    `playwright` (one smoke test).

---

## 3. Components

Tier 1 as drawn below. Tier 2 splits `merge` into snap → match → fit → trust (a Map); Tier 3 adds geofence_sync.

```mermaid
flowchart LR
  subgraph Phone["Phone web app (stable HTTPS origin)"]
    REC[Recorder<br/>devicemotion ~60 Hz + GPS 1 Hz] --> IDB[(IndexedDB<br/>chunks, pack, clips)]
    IDB --> UP[Uploader<br/>presigned PUT, retry]
    PACK[Hazard pack + coverage] --> WARN[Warner<br/>ahead test, timing, ring, beeps, clips]
    GPS[GPS fix] --> WARN
  end
  UP -->|60 s chunks| STORE[(Storage<br/>disk / S3)]
  UP -->|complete| API[API routes<br/>FastAPI / Lambda]
  API --> WF[Workflow<br/>in-process / Step Functions]
  WF --> D[detect] --> M["merge<br/>(match, severity, trust)"] --> P[publish]
  M --> HZ[(Hazard store<br/>SQLite / DynamoDB)]
  P --> STORE
  STORE -->|pack, clips, replay| PACK
  VOICE["make clips-polly<br/>(laptop, Amazon Polly)"] --> STORE
```

### 3.1 Phone web app: recorder and warner (`web/`)
- **One Start tap does four things** inside the same user-gesture handler on the main thread (iOS requires it; a
  permission request after a worker round-trip can be denied, WebKit bug 269706):
  1. `DeviceMotionEvent.requestPermission()` (iOS; feature-detected);
  2. `AudioContext.resume()` plus playing a silent buffer (overnight: a 1-sample Web Audio buffer, no `silent.mp3`),
     synchronously before any `await`, to unlock audio;
  3. `navigator.wakeLock.request('screen')`, re-acquired on `visibilitychange` (use a Safari tab, not a Home-Screen app,
     on iOS < 18.4);
  4. `geolocation.watchPosition({enableHighAccuracy: true, maximumAge: 0})`.
- **Recorder:** writes the SPEC §8.1 fields into typed-array ring buffers; flushes to IndexedDB every 5 s (crash
  safety); every 60 s becomes one gzipped columnar chunk (`CompressionStream('gzip')`). The **drive ID is a ULID made on
  the phone** at Start, because recording happens offline. The privacy trim (SPEC §3.5) is applied to GPS at Stop, before
  any upload. A clock pair is logged every 10 s.
- **Uploader** (the AWS part of Tier 1, built in W6; Friday's drives travel by Export drive + AirDrop instead): `PUT /v1/drives/{id}`
  (idempotent) → per chunk, ask for a URL and `PUT` the bytes → `POST complete`. Retries with backoff on `online`.
  State shown in My drives.
- **Warner** (Tier 1: ahead, timing, clips, plain screen; Tier 1b: ring, beeps, modes, exception states): runs on each
  GPS fix (1 Hz); `requestAnimationFrame` dead-reckons distance between fixes (1b, for the ring). Calls `ahead.ts`
  against the pack, applies the timing rules (`timing.ts`, SPEC §7.2), decays the trust score from the pack's
  `(s, tl, H)` with the device clock (SPEC §10.8), and drives the digits and clips (and, in 1b, the ring and beeps).
  **At Start, the pack and every clip are fetched and decoded into memory**, so nothing needs the network while
  driving (Tier 1, F7); the 1b service worker adds a reload in airplane mode. **Clips play through Web Audio:**
  `decodeAudioData` over ArrayBuffers read from Cache Storage / IndexedDB. This avoids the Range requests iOS Safari
  makes for `<audio>` (a full 200 from the Cache API may not play; UNVERIFIED on these phones), and it makes ducking the
  beeps simple. Workbox `RangeRequestsPlugin` is added only if `<audio>` is ever kept.
- **Desk demo and Replay "Hear it":** the same `warner` fed by a recorded GPS track instead of the live one.
- **Debug overlay** (`/debug` and a corner pill): measured motion rate, GPS accuracy, pack version and age, clips loaded,
  online/offline, queued chunks.
- **Themes and shared components** (`web/src/theme/`, `web/src/components/`): three switchable looks from the design
  drafts (`docs/design-drafts/`): `cockpit`, `vivid`, `sign`. `setTheme(id)` stores the choice in localStorage `sba.theme`
  and sets `data-theme` plus the `--sba-*` CSS variables on `<html>`. `LiveMap` takes its base map from `lib/mapstyle.ts`:
  Amazon Location Maps v2 (cockpit Monochrome Dark, vivid Standard Dark, sign Standard Light) when `VITE_LOCATION_KEY`
  and `VITE_LOCATION_REGION` are set at build time, otherwise OSM raster tiles painted like the draft, with the OSM
  attribution. Fonts are self-hosted in `web/public/fonts/` (SIL OFL, `LICENSES.md` there). `/gallery` shows every
  component with fake data.
- **App shell and stages** (`web/src/app.tsx`, `web/src/pages/`): a login gate sends every page but `/login` to
  `/login?next=…` while logged out (never during a recording). Home lists the three stages (Survey `/record`, Live map
  `/live`, Warn `/drive`) and past drives from `GET /v1/drives` with phone and stage filter chips; `/drives/:id` draws a
  drive on `LiveMap` (track, taps, live events, offline detections). `/record` and `/live` start the recorder with
  `stage` `survey` / `map`; `/live` and `/drive` turn on crash detection (`CrashOverlay` is mounted once in `App`).
  Same-origin `<a>` clicks are history pushes, so no link reloads the page mid-drive. The older tool pages (`/check`,
  `/debug`, `/drives`, `/map`, `/demo`, `/label`) keep the debug pill and follow the theme through aliased CSS vars.
  Roles (CONTRACTS §14): the `user` login gets `pages/userhome.tsx` (Live map, Warn, Road map, Look) and every page but
  `/`, `/live`, `/drive`, `/roadmap`, `/settings` (tools hidden) goes Home; `/roadmap` (both roles) maps the pack's breakers.
  `web/e2e/app.spec.mjs` drives the whole flow in all three themes against a fresh local stack.
- **Export drive:** downloads the raw chunks as one `.sba.zip`; `make import-drive ZIP=…` ingests it. This covers the
  per-origin storage trap (§6), and it is **how Friday's drives reach the laptop** (Export → AirDrop → import), so the
  tunnel is off the drive critical path.

### 3.2 Detector and the rest of the core (`sba/core/`)
Implements SPEC §8-§11 exactly, as pure functions. Constants come only from `params/*.json`; every output records
`params_version` and `params_hash`, so any number on screen traces back to its parameters.

### 3.3 Pipeline (`sba/pipeline/`)
**Per-drive pipeline, Tier 1** (`definition.py`, in order):
| step | reads | writes | notes |
|---|---|---|---|
| `detect` | `raw/<id>/chunk-*.json.gz`, `drive.json` | `derived/<id>/imu50.npz`, `track.json`, `detections.json` | checks every chunk exists; measured rate; detector level; SPEC §8; no store access |
| `merge` | detections, raw track, hazards near the track | Hazard (new or updated: class, severity, trust), Pass (raw facts + outcome), Drive summary | clusters by distance + heading (SPEC §9.4); records passes (SPEC §10.1); severity table (SPEC §11.7) for the breakers it touched; the count fold (SPEC §10.8) for the hazards it touched. Returns `touched: [hazard ids]` (≤ about 4 KB). One run at a time (no lock; §4.2) |
| `publish` | hazards (+ coverage points, 1b) | `pub/packs/<region>/pack-<version>.json` and `latest.json` | SPEC §14.7 |
| `finish` / `mark_failed` | — | Drive status, Run record | every step's failure routes to `mark_failed` |

**Tier 2 splits `merge`** into `snap` (always runs once added; corridor or SnapToRoads, falling back to the corridor
nearest-edge with `snap_failed`, so `seg_id` is always present), `match`, `fit` (one task over all breakers, returns
`refit`) and `trust` (a Map over `touched ∪ refit`, the log-odds fold). **Tier 3** adds `geofence_sync`.

**Rebuild** (`rebuild.py`, run by `make rebuild`): clears hazards, passes and coverage; clusters all detections from all
`done` drives in `started_at` order; scores every drive against the final hazard set (which backfills clean passes);
then severity, trust and `publish`. `make prove`, `make parity` and the seeded demo state all use it.

**Voice, Tier 1** (`tools/clips_polly.py`, run as `make clips-polly` by the owner): builds the 53-clip English list from
SPEC §7.6, calls Polly (neural Kajal, en-IN) once per clip with the owner's AWS profile, and writes
`pub/voice/en-IN/<clip_id>.mp3` plus `voice/manifest.json` (id, language, text, voice, engine `polly-neural`,
duration_ms, bytes, sha256, `file`, `mime`). `make voice-aws` later uploads the same files to the public bucket. No
Lambda is involved. **Fallback** (only if Polly is blocked at M0): `make clips-local` renders the same list with macOS
`say` (Rishi), converted with `afconvert -f mp4f` to `.m4a`; the manifest says `"engine": "macos-say"` and the UI labels
it "local voice". The phone plays whatever file the manifest names, so `.mp3` and `.m4a` keys never need to match.
**Tier 2:** the voice state machine renders the clips on AWS (AWS-MIGRATION §3.2), and Hindi (F11) and pothole (F3)
clips bring the set to 126.

### 3.4 API (`sba/api/`)
`routes.py` holds pure handlers `(method, path, query, headers, body) -> (status, headers, body)`. `local_server.py`
wraps them in FastAPI; `lambda_http.py` translates API Gateway HTTP API events to the same call. Write routes need the
header `x-sba-passcode` or `Authorization: Bearer <token>` from `POST /v1/auth/login` (`auth.py`: one shared account,
HMAC-signed 30-day tokens); the drive reads need the token (or the passcode). Contracts in §7 and CONTRACTS §14.

### 3.5 Pages
- **Map** (`map.tsx`, Tier 1) reads `/v1/hazards`. MapLibre GL JS draws the base map (§5, map provider) and pins
  coloured by grade, with a popup per pin. **Hazard detail** (`hazard.tsx`) is Tier 2.
- **Navigate** (`navigate.tsx`, 2026-12-19) posts `/v1/route` and draws the scored routes on the themed LiveMap; road
  quality on it is SIMULATED (`sba/sim/road_quality.py`) and tagged so on every card.
- **Replay** (`replay.tsx`, Tier 1b) reads only static files (`/replay/<drive>/…`), so it works at any hour off a static
  host. uPlot draws the trace.

---

## 4. Storage

### 4.1 One key convention for files
- Keys starting `raw/` or `derived/` go to the **private** namespace: `$SBA_DATA_DIR/raw-store/` locally, the private
  bucket on AWS.
- Keys starting `pub/` go to the **public** namespace with `pub/` stripped: `$SBA_DATA_DIR/public/` locally (served as
  static files), the public bucket behind CloudFront on AWS. So `pub/voice/hi-IN/x.mp3` is served at `/voice/hi-IN/x.mp3`.
- The public namespace holds `packs/`, `voice/`, `replay/`, `tiles/` (and on AWS, `app/`, the web build).

### 4.2 One table, identical in SQLite and DynamoDB
SQLite holds a single table `items(pk TEXT, sk TEXT, data JSON, PRIMARY KEY(pk, sk))` with **the same key strings as
DynamoDB**, so the access patterns can't drift.

| item | pk | sk | used for |
|---|---|---|---|
| Hazard | `CELL#<gh6>` | `HZ#<hazard_id>` | lookup by the 1-4 cells around a point; bbox queries |
| Pass | `HZ#<hazard_id>` | `PASS#<drive_id>#<crossing_seq:03>` | the trust fold; hazard page |
| Coverage [1b] | `COV#<gh6>` | `PT#<gh7>#<dir8>` | a driven point with heading and last_driven_at, for "no data" (Tier 2: `SEG#<way_id>` / `BIN#<dir>#<bin:04>`, per 50 m corridor bin) |
| Drive | `DRIVE#<drive_id>` | `META` | status, summary |
| Run | `RUN#<run_id>` | `META` | step list with status, duration, summary |
| Region index | `REGION#<name>` | `CELL#<gh6>` | list cells for a pack build without a scan (Tier 1 has one region) |
| Eval | `EVAL#latest` | `META` | a copy of `metrics.json`, written by `make prove` / `make publish-static` through this port; read by `/v1/eval/latest` |

**No match lock.** Matching is single-writer by schedule, not by a lease: `make push-drives` waits for each execution to
finish, and `complete` answers `409` while another run is RUNNING. The rebuild is canonical, so a race that slips through
is repaired by it. Stated as a limit.

Hazard ID: `hz_<gh6>_<ulid>`. It fits Amazon Location's geofence ID pattern (letters, digits, `-._`, ≤ 100 chars) and
embeds its lookup cell, so a read needs no index.

---

## 5. Ports and adapters (`sba/ports.py`)
**Tier 1 defines three ports: StorageAdapter, HazardStore, Workflow.** The other four below are written down so their
shapes don't drift, but they are not created until their tier starts: MapMatcher and Routes (Tier 2), Geofence
(Tier 3), TTS (Tier 2, only with the voice state machine; Tier 1's clips come from `tools/clips_polly.py`).

Each port is a Python `Protocol`. `SBA_*` env vars pick the adapter for each port independently; the default is
all-local.

```python
class StorageAdapter(Protocol):
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...
    def get_bytes(self, key: str) -> bytes: ...
    def list(self, prefix: str) -> list[str]: ...
    def presign_put(self, key: str, content_type: str, expires_s: int = 900) -> dict: ...  # {"url","headers","expires_in"}
    def public_url(self, key: str) -> str: ...
# local: files under $SBA_DATA_DIR; presign_put returns {api_base}/v1/_blob/<key>; the PUT checks only the
#        x-sba-passcode header (no signing: one laptop, one owner)
# aws:   S3; private raw bucket (presigned PUT), public bucket behind CloudFront

class HazardStore(Protocol):
    def get(self, pk: str, sk: str) -> dict | None: ...
    def query(self, pk: str, sk_prefix: str = "") -> list[dict]: ...
    def put(self, item: dict, if_absent: bool = False) -> bool: ...
    def update(self, pk: str, sk: str, set_: dict, expected_version: int | None = None) -> dict: ...
    def delete(self, pk: str, sk: str) -> None: ...
# local: SQLite (WAL mode), the §4.2 table;   aws: DynamoDB on-demand, same keys, float<->Decimal in the adapter

class Workflow(Protocol):
    def start(self, name: str, input: dict) -> str: ...      # returns run_id; same name twice -> same run
    def status(self, run_id: str) -> dict: ...                 # {"status","steps":[...],"console_url"}
# local: in-process runner over pipeline.definition (background thread; SBA_WORKFLOW_SYNC=1 in tests),
#        writes the RUN# item step by step, so the local UI shows the same step list as the AWS graph
# deferred: marks the drive "uploaded"; `make process DRIVE=…` runs it on the laptop later
# aws:   states:StartExecution on the hand-written chain that mirrors the same definition (a test keeps them equal);
#        start writes the RUN# item, status() maps DescribeExecution + GetExecutionHistory to the same step list and
#        writes the terminal status back to RUN# (sba/adapters/aws/sfn_workflow.py)

class MapMatcher(Protocol):                                 # Tier 2 (F26)
    def snap(self, fixes: list[dict]) -> list[dict]: ...   # each: {t, lat, lon, snapped_lat, snapped_lon, confidence}
# local: corridor nearest-edge (heading-aware), confidence None
# aws:   Amazon Location SnapToRoads in chunks of <= 200 points, then the same nearest-edge step for seg_id;
#        if the call fails, nearest-edge on raw GPS with snap_failed (seg_id always present)

class Geofence(Protocol):                                   # Tier 3 (SPEC F19)
    def put(self, hazards: list[dict]) -> None: ...
    def delete(self, hazard_ids: list[str]) -> None: ...
    def forecast(self, lon: float, lat: float, speed_kmh: float, horizon_min: float) -> list[dict]: ...
    # -> [{"hazard_id","event","nearest_m","eta_s","props"}], max 20, heading-agnostic by design
# local: haversine against confirmed hazards as 15 m circles, same cap and output shape
# aws:   Location geofence collection; BatchPutGeofence (<= 10 entries per call), ForecastGeofenceEvents

class TTS(Protocol):                                        # Tier 2 (voice state machine)
    def synth(self, text: str, lang: str, voice: str) -> tuple[bytes, str]: ...   # (audio, mime)
# local: macOS `say -v Rishi|Lekha` + afconvert -f mp4f -> .m4a, audio/mp4;   aws: Polly neural Kajal -> .mp3, audio/mpeg

class RouteProvider(Protocol):                               # Navigate (built 2026-12-19; CONTRACTS §15), SBA_ROUTES
    source: str                                              # "amazon-location" | "SIMULATED"
    def routes(self, origin: tuple, dest: tuple, max_alternatives: int = 2) -> list[dict]: ...
    # [{polyline: [[lon, lat]], distance_m, duration_s, via, geometry}]
# local (SBA_ROUTES unset|local, sba/adapters/local/fake_routes.py): SIMULATED, deterministic, no network: the path of
#        a recorded drive (derived/<id>/track.json) when one passes both points in order, plus synthetic arcs
# aws (SBA_ROUTES=aws, sba/adapters/aws/location_routes.py): geo-routes CalculateRoutes, Car, MaxAlternatives=2,
#        LegGeometryFormat=Simple
```

**Heading is never the geofence's job** (Tier 3). Amazon Location's forecast takes no heading (VERIFIED), so the local adapter
ignores heading too, and `core/ahead.py`'s direction test is applied afterwards on both. Local and AWS therefore give the
same answer.

**The map provider is web config, not a Python port.** `/v1/config` returns
`{"map": {"provider": "osm" | "pmtiles" | "amazon", "style_url": …}}`.
- **Tier 1, both backends:** MapLibre with a raster style over the OpenStreetMap tile server
  (`tile.openstreetmap.org`), with "© OpenStreetMap contributors" always shown. Light use with attribution is within
  the OSM tile usage policy as remembered (UNVERIFIED: re-read the policy before the deploy; if in doubt, use the
  PMTiles extract below). A darkening paint filter keeps it in the app's dark look.
- **Optional in Tier 1, otherwise Tier 2:** the Amazon Location Maps v2 style with an API key (AWS-MIGRATION.md §2),
  falling back to OSM if it fails to load.
- **Tier 1 fallback (only if the OSM policy check fails), otherwise Tier 2:** MapLibre + the `pmtiles://` protocol over a Bengaluru-area extract of the Protomaps OSM build
  (`tools/pmtiles_extract.sh`), dark theme, ODbL attribution.

**Geofence property packing** (Tier 3) (Amazon Location allows 3 properties, keys ≤ 20 chars, values ≤ 40 chars; VERIFIED):
`{"k": "breaker|3|20", "h": "184", "p": "0.97"}`. A unit test asserts the limits, locally too.

---

## 6. How the phone reaches the laptop
**The constraint.** Motion sensors, geolocation, the service worker and the wake lock all need a **secure origin
(HTTPS)**. IndexedDB and the service-worker cache are **per origin**, so an address that changes strands recorded drives
and cached clips. The phone needs a **stable HTTPS address**.

**In the car the phone never talks to the laptop.** It records into IndexedDB, warns from the cached pack, and uploads
when back on a network. The tunnel matters only for loading the app and uploading.

**One origin:** the Vite server proxies `/v1` to the API, so one tunnel carries both.

| option | stable? | how | verdict |
|---|---|---|---|
| **ngrok assigned dev domain** (the free plan gives one automatically assigned domain) | yes | `ngrok http --url=$SBA_NGROK_DOMAIN $SBA_PORT_WEB` | **Primary.** The free plan shows a browser warning page on first HTML load (tap once; the cookie lasts 7 days). Every `fetch` to the app's own origin sends `ngrok-skip-browser-warning: 1` (not a chunk PUT to S3: the extra header would need S3 CORS to allow it). One agent per free account. The free tier has monthly transfer and request quotas (about 1 GB; UNVERIFIED), so only the bundled app crosses it (below). |
| mkcert + LAN IP | yes, on one Wi-Fi | install mkcert; install and fully trust its root CA on the phone | Backup, home Wi-Fi only. |
| cloudflared quick tunnel | **no** (new random URL each run) | `cloudflared tunnel --url …` | Desk tests only, never for drives. |
| CloudFront (AWS) | yes, permanent | AWS-MIGRATION.md step M1 | Replaces the tunnel once AWS hosting is live. |

- Vite needs `server.allowedHosts` (and `preview.allowedHosts`) to include the ngrok domain.
- **The phone only ever loads `make preview` (the bundled app) over the tunnel,** never `make dev`'s unbundled modules.
  The service worker only runs in a built app anyway. The PMTiles map and the Replay video are opened on the laptop
  only, so they never cross the tunnel (in Tier 1 the OSM tiles come straight from OSM, not over the tunnel).
- At L0, check the ngrok dashboard's usage and that the first HTML load is the app, not the warning page. Once the
  service worker exists (Tier 1b, T6), check that its precache holds real assets rather than the warning page: 53/53
  English clips with the right content type.
- **Origin switch rule:** before a phone moves from the ngrok origin to CloudFront, every drive on it must show
  "uploaded" (or be exported with "Export drive"). The new origin then re-downloads the pack and clips once, online.
- Ports come from `SBA_PORT_API` and `SBA_PORT_WEB` (pick free ports; never 5000, 7000 or a framework default).
- **Backup capture:** Sensor Logger records on the same or a second phone; `make import-sensorlogger ZIP=…` converts its
  zip into the drive format with `source: sensor_logger`. A web-app failure in the car never loses a drive.

### 6.1 Offline behaviour
| asset | cached how | needed to warn? |
|---|---|---|
| App shell | Workbox precache (Tier 1b); in Tier 1 the page stays open for the whole drive | yes (a reload needs 1b) |
| Hazard pack (+ coverage, 1b) | fetched at drive start and on `online`; kept in IndexedDB with its version; decayed on the phone | yes |
| Voice clips | Tier 1: the whole manifest fetched and decoded into memory at Start. Tier 1b: also cache-first in the service worker; UI shows "53/53 clips cached". Played with Web Audio `decodeAudioData` (§3.1), so no Range request is involved | yes |
| Base map | online only (OSM tiles in Tier 1); an offline base map is Tier 3 (size UNVERIFIED, likely tens of MB) | **no**: the warning screen has no map |
| Recording | IndexedDB chunks; idempotent per sequence number | — |

GPS in airplane mode on the test phones is DAY-1 MEASURE (SPEC T4). A Wi-Fi-only iPad has no GPS (SPEC T7).

---

## 7. API contracts (`/v1`, JSON, identical on both backends)
Errors are `{"error": {"code": "…", "message": "…"}}`. 🔒 = needs `x-sba-passcode` **or** `Authorization: Bearer <token>`;
🔑 = needs the Bearer token (or the passcode). CORS allows `ngrok-skip-browser-warning` and `authorization`.

| method + path | request | response |
|---|---|---|
| `GET /v1/health` | — | `{"ok":true,"adapters":{"storage":"local","store":"sqlite","workflow":"inproc"},"params_version":"p3","git_sha":"…"}` (Tier 2/3 ports appear here once built) |
| `GET /v1/config` | — | `{"map":{…},"pack_url":"/packs/blr/latest.json","voice_manifest_url":"/voice/manifest.json","thresholds":{"speak":1.5,"chime":0.5}}` (Tier 2 log-odds: `{"speak":0.8,"chime":0.5}`) |
| `PUT /v1/drives/{id}` 🔒 | the SPEC §14.1 drive record (id = phone-made ULID) | `201` first time; `200` on an identical repeat: `{"drive_id","chunk_prefix":"raw/<id>/"}` |
| `POST /v1/drives/{id}/chunks/{seq}/url` 🔒 | `{"content_type":"application/gzip","bytes":81234}` | `{"url","headers":{"Content-Type":"application/gzip"},"expires_in":900}` (local: `/v1/_blob/…`, the PUT needs the `x-sba-passcode` header; AWS: S3 presigned PUT) |
| `PUT <url>` | gzip chunk | `200`; the same seq overwrites (idempotent) |
| `POST /v1/drives/{id}/complete` 🔒 | `{"n_chunks":15,"ended_at":…,"attempt":1}` | `202 {"run_id":"<id>-a1","workflow":"inproc"\|"stepfunctions"\|"deferred","console_url"}`. Idempotent: run name `<drive_id>-a<attempt>`; a retry after failure sends `attempt+1`. `409` lists missing chunks, or names the run that is still RUNNING (one pipeline run at a time, §4.2). |
| `POST /v1/auth/login` | `{"username","password"}` | `200 {"token","user","expires_at_ms"}` / `401` (CONTRACTS §14) |
| `GET /v1/drives?device_id=&stage=&limit=100` 🔑 | — | `{"drives":[summary…],"devices":[{"device_id","device_name","n_drives"}]}` newest first (CONTRACTS §14) |
| `GET /v1/drives/{id}` 🔑 | — | `{"drive":summary,"track":[[t_s,lat,lon,speed_kmh]≤2000],"labels","live_events","detections"}` plus the legacy `{"drive_id","status","run_id","quality":{"rate_hz","level","gps_acc_p50"},"summary":{"duration_s","detections","hits","cleans","new_hazards"}}` the uploader polls (CONTRACTS §14). Before processing the track is `[]` unless `?track=raw` (the detail page; reads the raw chunks) |
| `GET /v1/packs/<path>`, `GET /v1/voice/<path>` | — | the public file (pack, voice clip) through the API, for hosts without CloudFront (Amplify rewrites `/packs/<*>` here) |
| `GET /v1/runs/{run_id}` | — | `{"status":"SUCCEEDED","steps":[{"name":"detect","status":"ok","ms":812,"summary":{"candidates":17}}…],"console_url"}` |
| `GET /v1/hazards?bbox=…&min_state=unconfirmed` | — | GeoJSON; properties `{id,class,grade,advised_speed_kmh,s,state,n_hit,n_clean,last_seen,heading_deg}`, s decayed to now (Tier 2: `p` and `min_p`) |
| `GET /v1/hazards/{id}` | — | the SPEC §14.6 hazard + `"passes":[…]` (feeds the Tier 1 popup) |
| `GET /v1/ahead?lat=&lon=&speed_kmh=&heading_deg=&horizon_s=30` | — | `{"source":"local"\|"location-service","items":[{"hazard_id","class","grade","advised_speed_kmh","p","distance_m","eta_s"}],"dropped_opposite":1}` (Tier 3) |
| `POST /v1/route` 🔑 | `{"from":{"lat","lon"},"to":{"lat","lon"}}` | up to 3 car routes, each with `distance_km, duration_min, breakers{count,positions}, quality_mean, poor_km, score, polyline, recommended`; top-level `"quality_source":"SIMULATED"`, `routes_source` (CONTRACTS §15; replaces the planned `GET /v1/routes/compare`) |
| `GET /v1/eval/latest` | — | the `EVAL#latest` item (a copy of `metrics.json` written by `make prove` / `make publish-static` through the HazardStore port) |
| `POST /v1/admin/reset-demo` 🔒 (Tier 1b) | `{}` | `{"restored":"seed-v1"}`. **Local only.** On AWS, `make reset-demo` runs on the laptop with the owner's profile, so the `api` role needs no delete rights |

Packs, clips and replay bundles are **static files**, not API routes, so the phone caches them like any asset.

**Overnight additions:** the blind label routes `GET /v1/label/drives`, `GET /v1/label/{id}/trace`,
`GET|PUT /v1/label/{id}/labels` (PUT 🔒) and the local static `/packs/*`, `/voice/*`; see `docs/CONTRACTS.md`.

---

## 8. Configuration (`.env.example`)
```
SBA_STORAGE=local          # local | s3
SBA_STORE=sqlite           # sqlite | dynamodb
SBA_WORKFLOW=inproc        # inproc | stepfunctions | deferred
# Tier 2/3 ports, absent in Tier 1:
# SBA_MATCHER=corridor     # corridor | location       (Tier 2)
# SBA_GEOFENCE=none        # none | local | location   (Tier 3)
# SBA_TTS=polly            # polly | say               (Tier 2 voice state machine; clips_polly.py uses the profile)
# SBA_ROUTES=local         # local (SIMULATED, default) | aws (Amazon Location; the api Lambda sets it). POST /v1/route
SBA_DATA_DIR=./.sba-data   # local storage root; public/ is served as static files
SBA_SQLITE_PATH=./.sba-data/sba.db
SBA_PORT_API=
SBA_PORT_WEB=
SBA_NGROK_DOMAIN=
SBA_WRITE_PASSCODE=        # local only; on AWS it lives in SSM Parameter Store
# SBA_LOGIN_USER=admin123 SBA_LOGIN_PASS=admin123   # the admin login (local defaults; + user123/user123 role user; AWS: SSM /sba/login)
# SBA_AUTH_SECRET=          # token-signing secret; unset = random per API process (AWS: SSM /sba/auth-secret)
SBA_PARAMS=sba/params/frozen.json   # sba/params/default.json until the freeze
SBA_CONTRIBUTOR_KEY=drive  # drive (evaluation/demo) | device_day (product)
# SBA_CORRIDOR=data/roads/corridor.geojson # Tier 2; sba/data/corridor.geojson inside the Lambda bundle
# AWS (filled by tools/outputs_to_env.py from stack outputs into the gitignored .env.aws; never committed)
SBA_BUDGET_EMAIL=          # .env.aws only; passed as `cdk deploy -c budgetEmail=…`, never in cdk.context.json
AWS_REGION=ap-south-1
AWS_PROFILE=winterhacks    # the only profile this repo uses (CLAUDE.md)
SBA_BUCKET_RAW=  SBA_BUCKET_PUBLIC=  SBA_TABLE=  SBA_PIPELINE_ARN=
SBA_API_URL=  SBA_CLOUDFRONT_DOMAIN=  SBA_PUBLIC_BASE=https://<cloudfront>  SBA_API_BASE_URL=https://<cloudfront>/v1
SBA_PASSCODE_PARAM=/sba/write-passcode   # set in the api Lambda; config.write_passcode() reads SSM once per cold start
SBA_LOGIN_PARAM=/sba/login  SBA_AUTH_SECRET_PARAM=/sba/auth-secret   # set in the api Lambda (sba/api/auth.py)
SBA_POLLY_VOICE=Kajal  SBA_POLLY_ENGINE=neural
# SBA_VOICE_ARN=  SBA_GEOFENCE_COLLECTION=sba-hazards     (Tier 2 / Tier 3)
# web, build time
VITE_API_BASE=/v1  VITE_MAP_PROVIDER=osm
# VITE_LOCATION_KEY=  VITE_LOCATION_REGION=ap-south-1   (optional: Amazon Location base map; else OSM)
# VITE_PMTILES_URL=/tiles/blr.pmtiles   (Tier 2)
```
**Valid combinations.** On the laptop any mix works (the local API can read S3 and write DynamoDB, which is how
`make process` and `make rebuild` run against AWS). **Inside Lambda** there is no lasting disk or process, so `config.py`
refuses to start unless `SBA_STORAGE=s3`, `SBA_STORE=dynamodb`, and `SBA_WORKFLOW` is `stepfunctions` or `deferred`
(and, in Tier 2, `SBA_TTS=polly` for voice functions). Matcher, geofence and routes may stay `corridor`/`none` in Lambda:
they are pure computation.

---

## 9. How to run it

### 9.1 First time
```
make setup        # uv python install 3.12; uv sync (+ eval extra); npm ci in web/; checks ngrok is installed
cp .env.example .env   # fill the two ports, the ngrok domain and a local passcode
make clips-polly       # the owner runs it once M0 shows Polly works: the 53 English clips, rendered from the laptop
make clips-local       # fallback only, if Polly is blocked: the same 53 clips via macOS `say` (Rishi en_IN), labelled
# Tier 2: make fetch-corridor (OSM ways for the loop -> data/roads/corridor.geojson)
```

### 9.2 Daily loop
```
make dev          # FastAPI on $SBA_PORT_API + Vite on $SBA_PORT_WEB (proxies /v1); laptop browser only
make preview      # the built app over the ngrok tunnel: the ONLY thing the phone loads
                  # phone: open https://$SBA_NGROK_DOMAIN , Record or Drive
make process DRIVE=<id>   # run the pipeline for one drive (deferred mode)
make rebuild      # deterministic rebuild of hazards, passes, coverage, pack
make prove        # the proof (offline, committed data) -> results/prove/
```

### 9.3 All Make targets
| target | does | AWS? |
|---|---|---|
| `setup` | toolchain and dependencies | no |
| `dev` / `tunnel` / `preview` | local servers; tunnel alone; built app over the tunnel | no |
| `test` | `pytest tests/unit tests/contract -q` and `vitest run` | no (moto for the one DynamoDB round-trip test) |
| `e2e` | a SIMULATED drive through the in-process workflow; compares `hazards` and pack with golden files | no |
| **`prove`** / `prove DRIVE=…` | SPEC §13.6: every reported number, plots, replay bundles; fails if headline numbers move; refuses any drive with `simulated: true` (with none left: prints "no labelled real test drives yet", writes nothing, exits 0) | no |
| `prove-sim` | synthetic plumbing tests (SIMULATED; never quoted as accuracy) | no |
| `prove-crawdad` | [Tier 2] SPEC §13.7, if the data was fetched (`SBA_CRAWDAD_DIR`) | no |
| `process DRIVE=…` / `rebuild` | run one drive; full deterministic rebuild | optional (whatever the env points at) |
| `rebuild UPTO=<drive_id>` | deterministic rebuild over the drives up to and including that one (in `started_at` order): films the "after one drive" pack state, and re-shoots it after `reset-demo` (Tier 1, W3 merge package) | optional (whatever the env points at) |
| `freeze-params` | writes `sba/params/frozen.json`, prints its hash for LEARNINGS | no |
| `tune` [GRID=… OUT=…] | (overnight addition) grid-searches detector DEFAULTs on the **dev** drives named in `data/split.json` only, prints P/R per row and suggested grade cut points; never writes params | no |
| `sync DRIVE=… VIDEO=…` | (overnight addition) dashcam sync per SPEC §13.3 → `sync.json` | no |
| `freeze-fixture DRIVE=…` | crops a drive to the route polygon into `data/drives/<id>/` (overnight: the export layout, not Parquet; CONTRACTS §9) | no |
| `label DRIVE=…` | opens the minimal label page (`/label`, detections hidden) for that drive; from Tier 1b, `/replay?mode=label` | no |
| `clips-local` | the `say` voice pack (fallback only) | no |
| `clips-polly` | the 53 English Polly clips rendered from the laptop (`tools/clips_polly.py`, profile `winterhacks`); writes the manifest | yes (owner runs) |
| `import-sensorlogger ZIP=…` / `import-drive ZIP=…` / `import-crawdad DIR=…` [T2] | converters into the drive format | no |
| `synth` | a SIMULATED drive for development (refused by `prove`) | no |
| `reset-demo` [1b] | restores the seeded store and pack (on AWS: from the laptop, owner's profile) | target env |
| `publish-static` | copies `results/prove/replay/` (1b) into `pub/replay/` through the Storage port (and the PMTiles tiles into `pub/tiles/`, Tier 2), and writes `EVAL#latest`; with `ENV=aws` also invalidates `/replay/*` | target env |
| `secrets-scan` | `gitleaks detect` over tree and history, with `.gitleaks.toml` adding rules for the 12-digit account ID and Location keys (`v1.public.…`, if Tier 2 adds them) | no |
| `bundle` / `synth-cdk` / `deploy` / `web-deploy` / `voice-aws` / `smoke-aws` / `push-drives` / `parity` / `pull-derived` [T2] | AWS: see AWS-MIGRATION.md §6 (`deploy` only prints the command for the owner) | yes |
| `push-drives ONLY=<drive_id>` | pushes one drive through the deployed API and waits for its execution (Tier 1, W6): films the after-one-drive and after-two-drives beats on AWS | yes |

---

## 10. Testing
| layer | what | how |
|---|---|---|
| Detector | synthetic half-sine humps (3.5 m chord, 8 cm rise) at 15-40 km/h are found and placed within 2 m (at 10 km/h the SIMULATED jolt is below T_min, a correct physical miss; overnight note); braking ramps and turns rejected; jittery `interval` resampled; (Tier 2) polarity +1 for an up-bump, −1 for a drop | pytest + hypothesis on SIMULATED data |
| Trust | Tier 1: the SPEC §10.8 worked sequence reproduced exactly (Tier 2: SPEC §10.2); a re-processed drive changes nothing; three crossings in one drive give three passes, of which only the first votes; slow passes are neutral; the read-time decay equals the fold's | pytest |
| Advised speed | Tier 1: the SPEC §11.7 table, its grade edges, "slow down" with fewer than 2 hits in range. Tier 2: recovers a known (q, γ) from noisy synthetic passes; the guard triggers the band table; never above v_cap + 5 | pytest |
| Geo / ahead | geohash cells around a cell edge; heading wrap 359°/1°; opposite carriageway silent; 20 m service lane silent; stationary; reversing | **`tests/vectors/ahead.json`, run by pytest and vitest** |
| Timing | SPEC §7.2 worked table reproduced; spoken distance never exceeds the real one | vitest |
| Packing [T3] | geofence properties within limits; hazard IDs match the Location pattern | pytest |
| Contract | a float → Decimal → float round trip through the DynamoDB adapter under moto; one parametrised suite runs every StorageAdapter/HazardStore behaviour against the local and the AWS adapters; the pipeline gives equal hazards and passes on both (`make parity` comparison 2 in miniature) | pytest + moto |
| Chain | the CDK chain's Task names equal `definition.STEPS`; (Tier 2) the Lambda bundle contains `sba/data/corridor.geojson` | pytest |
| Order | the same 4 drives in 2 orders give identical hazards and passes after `rebuild` | pytest |
| E2E | `make e2e` | pytest |
| Proof | `make prove` regression gate against `data/expected.json`, run by a git **pre-push** hook (no CI; pre-push rather than pre-commit, so frequent commits stay fast) | script |
| Web | warner and timing in vitest; (1b) one Playwright smoke: Replay loads and its header numbers equal `eval.json` | vitest, Playwright |
| Field | SPEC §18.2 T1-T11, results in `docs/evidence/` | checklist |

Overnight agents may write tests and docs only, with no AWS credentials.

---

## 11. Observability
- **Logs:** one JSON line per event `{"ts","level","drive_id","run_id","step","msg",…}`, to stdout and
  `.sba-data/logs/*.jsonl` (CloudWatch on AWS). The drive ID is on every line, so one search follows a drive end to end.
- **Run records:** each step writes status, duration and a small summary to `RUN#<run_id>`; `/v1/runs/{id}` and the
  debug page show the same step list on both backends.
- **Per-drive metrics line:** rate_hz, detector level, detections, hits, cleans, new_hazards, pipeline_ms (CloudWatch Embedded
  Metric Format on AWS; the same line locally).
- **Phone:** the debug overlay, plus `client_log` (permission results, wake-lock losses, audio unlock state, measured
  rate) uploaded with every drive, so field failures can be diagnosed afterwards.

---

## 12. Parity: why local and AWS give the same numbers
1. Same pure functions, same `sba/params/frozen.json`, same pipeline definition.
2. Same keys and item shapes in SQLite and DynamoDB (§4.2); the one moto test covers the float/Decimal boundary, and
   `make parity` comparison (2) covers the rest.
3. Tier 1 has no matcher: both backends use raw GPS and heading. (Tier 2: the same nearest-edge step after either
   matcher; when AWS snapping is used, `make pull-derived` copies AWS's `snapped.json` into `data/drives/<id>/`, and
   `make prove` uses it, so local and AWS numbers can't diverge.)
4. Everything reported comes from a rebuild. Parity compares like with like: (1) the DynamoDB state after the Step
   Functions runs (drives pushed one at a time, in `started_at` order) against a local in-process run of the same drives
   in the same order, which tests the Lambdas; (2) a laptop rebuild over SQLite against a laptop rebuild over DynamoDB.
5. `make parity` (AWS-MIGRATION.md §6) diffs hazards and passes: within 1e-6 in Tier 1 (and with the corridor matcher),
   within 5 m with SnapToRoads (Tier 2). The public claim is "Step Functions results equal the local run in the same order".

---

## 13. `THIRD_PARTY.md` specification (the README "Credits" section mirrors it)
The event rule: anything not written here needs a credit and a licence that allows its use. Every licence below is
re-read at the project's own page when the dependency is added (UNVERIFIED until then); a row is added the moment a new
dependency, asset or source appears.

| item | licence / status | where it shows |
|---|---|---|
| **Code, web:** MapLibre GL JS (BSD-3), pmtiles (BSD-3), uPlot (MIT), Preact (MIT), Workbox (MIT), vite (MIT), vite-plugin-pwa (MIT), vitest (MIT), Playwright (Apache-2.0), `ulid` (MIT) | as listed | THIRD_PARTY.md |
| **Code, Python:** numpy (BSD-3), scipy (BSD-3), FastAPI (MIT), uvicorn (BSD-3), pandas (BSD-3), pyarrow (Apache-2.0), matplotlib (Matplotlib licence, BSD-style), pytest (MIT), hypothesis (MPL-2.0), moto (Apache-2.0), boto3 (Apache-2.0), aws-cdk-lib + constructs (Apache-2.0), `python-ulid` (MIT) | as listed | THIRD_PARTY.md |
| **Font:** Inter, with tabular figures (`font-feature-settings: "tnum"`) | SIL OFL 1.1 | THIRD_PARTY.md; licence file shipped in `web/public/fonts/` |
| **Icons and glyphs** (hump, dot, triangle, arrows) | made by us (inline SVG) | THIRD_PARTY.md says so |
| **Audio:** beep, tick and chime WAVs (no `silent.mp3`: no MP3 encoder overnight; audio unlock plays a 1-sample Web Audio buffer instead) | made by us (`tools/gen_audio.py` synthesises them) | THIRD_PARTY.md says so |
| **Voice clips** | rendered by us with Amazon Polly (Kajal) under the AWS service terms; a fallback pack with macOS `say` only if Polly is blocked (never published in the video) | THIRD_PARTY.md; manifest `engine` |
| **Map tiles, Tier 1:** the OpenStreetMap tile server | ODbL data; "© OpenStreetMap contributors"; the OSM tile usage policy (re-read before the deploy) | on the map, every take; THIRD_PARTY.md |
| **Map data, Amazon Location** (optional / Tier 2) | the data-provider attribution the Maps v2 style supplies, shown by MapLibre's AttributionControl, always on | on the map, every take |
| **Map data, PMTiles** (Tier 2): OpenStreetMap data via the Protomaps basemap build | ODbL; "© OpenStreetMap contributors" + Protomaps attribution | on the PMTiles map; THIRD_PARTY.md; `data/README.md` |
| **Corridor** (Tier 2): OSM ways from the Overpass API (`data/roads/corridor.geojson`) | ODbL | `data/README.md`, THIRD_PARTY.md |
| **Dataset:** CRAWDAD jiit/accelerometer (IEEE DataPort), only if Tier 2's F20 is built | CC BY 4.0; caption on every screen that shows it: "Data: CRAWDAD jiit/accelerometer (IEEE DataPort), CC BY 4.0"; the Replay header carries it for any CRAWDAD drive | video, Replay, THIRD_PARTY.md |
| **Standard:** IRC:99-2018 Tables 3.1 and 3.2 (J* basis in Tier 1; band table and v_IRC in Tier 2) | cited as a reference; values used for computation, the document not redistributed | SPEC §11, README, THIRD_PARTY.md |
| **Method** (Tier 2): SmartRoadSense speed power law (PMC article, SPEC §19) | cited; the method re-implemented by us, no code copied | README, THIRD_PARTY.md |
| **Prior art** named in the pitch (Pothole Patrol, Nericell, Jain et al., Intents Go, Ather, Waze) | cited by name and link; nothing copied | README, PRIOR-ART-COMPARISON.md |
| **Statistics on screen:** MoRTH *Road Accidents in India 2024*; the airport-fog news report; the sunrise times | cited with URL and access date | video captions, README, SPEC §19 |


---

## 14. Architecture risks
- **iOS motion rate** is DAY-1 MEASURE; it decides the 50 Hz vs 25 Hz profile.
- **The ngrok warning page** may interfere on first load; it is one tap, and CloudFront removes it after M1.
- **The OSM tile server** is a shared community service with a usage policy; if the deploy would break it (UNVERIFIED),
  the PMTiles extract is the swap (one style URL; a Tier 1 fallback of about 1 agent-hour, paid from slack).
- **Per-origin storage:** the origin switch rule (§6) prevents stranded drives; "Export drive" is the escape hatch.
- **scipy in the Lambda zip:** expected well under the 250 MB unzipped limit; `make bundle` prints the size, and a
  container image is the fallback if it doesn't fit (UNVERIFIED until the first bundle).
- **SQLite vs DynamoDB semantics:** no conditional-write lease is used; floats cross the Decimal boundary in one tested
  place; `make parity` (2) compares the two stores on the same rebuild.
