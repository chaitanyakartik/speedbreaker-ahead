# Morning brief: overnight build (Thu Dec 17 → Fri Dec 18)

Branch **`overnight-1`** (pushed). The whole Tier 1 local chain runs on the laptop: record → export → import → detect → merge → pack
→ map and voice warning. Nothing has run on a real phone or a real drive yet; those checks are listed below. **No AWS
calls were made** (`cdk synth` only). Every number produced tonight came from SIMULATED data, and every SIMULATED output
is labelled.

## 1. What's done (HANDOFF scope, in order)
| # | item | state | where |
|---|---|---|---|
| 1 | Skeleton: layout, Makefile, `.env.example`, `.gitignore`, `.gitleaks.toml`, README skeleton | done | root; `docs/CONTRACTS.md` pins the shared shapes |
| 2 | Recorder PWA: motion + GPS, iOS permission tap, wake lock, rate readout from `event.timeStamp` (raw `event.interval` shown beside it), `/debug` + corner pill, sync taps, passenger pad, 5 s crash-safe flush, 60 s gzipped chunks, privacy trim, **Export drive** (`.sba.zip`, plus Share/AirDrop), crash recovery | done, browser-tested only | `web/src/pages/{record,check,drives,debug}.tsx`, `web/src/lib/` |
| 2b | Sensor Logger importer | done, **untested on a real export**; the column names are guesses and it refuses layouts it doesn't know | `tools/import_sensorlogger.py` |
| 3 | Detector levels 0/1, the severity table, the SIMULATED generator, unit tests | done | `sba/core/detect/`, `sba/core/severity/table.py`, `sba/sim/` |
| 4 | Local API, SQLite store, in-process workflow, Tier 1 merge (passes, count trust with decay), rebuild, pack, `GET /v1/hazards` | done | `sba/api/`, `sba/adapters/local/`, `sba/pipeline/`, `sba/core/{geo,trust,pack}.py` |
| 5 | Warning view: `/drive` (plain Tier 1 screen; pack and clips held in memory at Start), `/map` (MapLibre + OSM, pins by grade, legend, popup), `/demo` (desk demo, REPLAY, 1×/2×/4×, "Hear it") | done, browser-tested only; the voice is a **placeholder** (browser speech) until `make clips-polly` | `web/src/pages/{drive,map,demo}.tsx` |
| 6 | `make prove-sim` (SIMULATED, writes `results/prove-sim/`, gitignored) and `make prove` (refuses simulated drives; prints `no labelled real test drives yet`, writes nothing, exits 0) | done | `sba/eval/` |
| 7 | CDK: three stacks (`SbaStateful`, `SbaCompute`, `SbaWeb`); **`cdk synth` only, never deployed**; a test checks the state-machine chain equals `STEPS` | done | `infra/`, `make bundle`, `make synth-cdk` |

Checked on a **fresh clone** of `overnight-1`: `make setup`, `make test` (127 Python passed and 1 skipped, which is the CDK
chain test that runs after `make synth-cdk`, where it passes; 92 web tests passed), `make prove-sim`, `make prove` (exit 0),
`make synth-cdk`. `gitleaks` is clean over the tree and the full history.

**End-to-end runs tonight:**
- Headless Chromium recorded 70 s of injected motion + GPS → Export drive → `make import-drive` → `make process`:
  SUCCEEDED.
- Two SIMULATED drives over one route → the breakers went from Unconfirmed to Confirmed, each with a table speed.
  `make rebuild` matched to within 1e-6.
- A phone-format export labelled `real` (`source: pwa`, `status: on_phone`), with the privacy trim on (62 of 73 fixes
  nulled) → `import-drive` + `process`: SUCCEEDED. So did a drive with every GPS position null and one with no fixes
  at all: 0 hazards, no crash.
- The format path from chunks to detections is exercised only by SIMULATED drives, which use the same chunk format. No
  browser-recorded drive has produced a detection yet: its injected motion had no humps.

## 2. Start it on the laptop
Once: install `uv`, Node 22 and `ngrok` (`brew install uv node ngrok`), and log ngrok in with your authtoken. Then:
```
git fetch && git checkout overnight-1
make setup
cp .env.example .env
#   SBA_PORT_API=8731  SBA_PORT_WEB=8732  SBA_NGROK_DOMAIN=<your-free-dev-domain>.ngrok-free.app
#   SBA_WRITE_PASSCODE=<any string>  (needed only by the upload API; Friday's drives travel by Export)
make test                 # optional, ~20 s
make preview              # terminal 1: builds the PWA, serves it and runs the API; /v1, /packs and /voice are proxied
make tunnel               # terminal 2: ngrok http --url=$SBA_NGROK_DOMAIN 8732
```
- Laptop browser: `http://localhost:8732` (Map, `/demo`).
- `make dev` gives the unbundled app with hot reload, on the laptop only.

## 3. Open it on the phone over HTTPS
1. In Safari (a normal tab, **not** a Home Screen app) open `https://<SBA_NGROK_DOMAIN>`.
2. ngrok's free plan shows a warning page on the first load. Tap **Visit Site** once; the cookie lasts 7 days.
3. Home → **Pre-flight** (`/check`): tap Start and allow Motion and Location. Every row should go green or amber.
4. **Motion rate:** the Sample-rate row and the corner pill show Hz, measured from `event.timeStamp`.
   - Whole-millisecond timestamps read as 62.5 or 58.8 Hz, which is normal.
   - The raw `event.interval` is on `/debug`.
- **Standalone rate test (T1):** `https://<domain>/motion-test.html`.
- **Fallback, not wired up yet:** mkcert + LAN IP would need `vite preview --https` with the mkcert certificates. If
  ngrok fails, record with **Sensor Logger**.

## 4. Before the 07:00 drive (owner)
**On-device tests, at L0 (06:00), about 30 min.** Write one pass/fail line each in `docs/LEARNINGS.md`.
- [ ] **T9:** the phone opens the app over ngrok and `/debug` shows motion events arriving.
- [ ] **T11:** one Start tap on `/record` gives the motion prompt, the wake lock (pill or `/debug` says `held`) and GPS. If
      not, note which part failed. The two-tap fallback is not built.
- [ ] **T1:** the Hz reading over 60 s, phone still. **≥ 45 Hz** gives the 50 Hz profile. **25-45 Hz** still records
      (the low profile, breakers only). **Below 25 Hz** is refused by the detector, so use Sensor Logger.
- [ ] **T4:** GPS fix time and accuracy in airplane mode (the pre-flight Location row).
- [ ] **2-minute test recording (L0):**
  1. Record → Start → "Dashcam rolling?" Yes → two firm knuckle taps on the dashboard. Check the peak readout.
  2. Drive or walk 2 min. Tap [Breaker] once to try the pad.
  3. Stop is a **2 s long-press**, then the second sync tap.
  4. **Export drive**, then AirDrop it to the laptop.
  5. On the laptop: `make import-drive ZIP=~/Downloads/<id>.sba.zip`, then `make process DRIVE=<id>`.
  6. It must print `SUCCEEDED` and a motion rate. `level 1` needs a still, mounted phone part of the time; a hand-held
     walk may give `level 0`.
  - **Do it with the phone in the mount and "start is on the test route" ON.** With the toggle off, a test shorter than
    600 m has every GPS fix nulled by the 300 m privacy trim. That still processes, but with no positions and no
    hazards.
- [ ] **T5:** the sound check on `/drive` → Start: "Warnings on. Offline pack ready." in browser speech (silent switch off,
      volume up).
- [ ] **T8:** the sync double tap shows in both the dashcam audio and the peak readout.

**Mount and recording rules for S1:**
- Rigid windscreen or dash suction mount. Don't touch or remount the phone during a lap: the detector assumes one gravity
  direction per drive and flags `mount_moved`.
- Screen on, charger in, Auto-Lock set to Never (the wake lock is best-effort). Keep the app in the foreground. Locking
  the screen or switching apps pauses motion data, and the gap is stored as a gap.
- Don't swipe back from the screen edge in Safari: it leaves the page. A reload mid-drive is recoverable from
  **My drives → Finalise → Export**, losing at most 5 s.
- **Each lap is its own drive:** Stop, Export, then Start again (SPEC C4). On laps that start on the test route, turn on
  **"start is on the test route"**. Otherwise GPS within 300 m of the start and end is nulled.
- **Run Sensor Logger in parallel as insurance** (SPEC §5.1). Its importer is untested on a real export, so send me (or
  the morning agent) one real export and expect a small fix-up.

**After the laps:** export and import every lap, then `make process DRIVE=<id>` for each, or `make rebuild`. Then:
- `/map` on the laptop shows the pins.
- `/drive` on the phone, or `/demo` with a lap's `.sba.zip` dropped in, plays the warnings.

## 5. Not done, open questions and risks
- **Not built tonight (later work packages):** the uploader (Upload is a disabled placeholder), AWS adapters,
  `freeze-fixture`, `freeze-params`, sync xcorr, the minimal `/label` page, `gen_audio.py`, and Tier 1b (no ring, beeps, fog/night, service worker or Replay).
- **`make clips-polly` is written but never run** (it needs your AWS profile). Its MP3 duration parser was tested only on
  hand-built frames. Until it runs, every warning uses browser speech and is labelled "placeholder voice".
- **Detector decisions to review before the freeze** (in `docs/LEARNINGS.md`, and marked "overnight deviation" in SPEC
  §8.6, §8.7, §6.2 and STACK-LOCAL §10):
  1. **Hit length:** it now counts time above 0.5 T until the rear axle arrives. Read literally, the rule capped it at
     ~1.47 m and made slow humps `bump_unknown`.
  2. **Rumble:** the rule now also requires `hf_frac ≥ 0.35`. Read literally, a smooth hump's lobes were classed as
     rumble and never spoken.
  3. **The likely real miss:** SPEC §8.5 drops a hump crossed while braking hard unless at least 30% of its energy is
     above 3 Hz. Drivers brake into breakers, so check this on D1 first.
  4. **10 km/h humps:** a 3.5 m / 8 cm hump at 10 km/h is below T_min in simulation, so STACK-LOCAL §10's "10-40 km/h"
     holds only from 15 km/h.
- **Spec conflict:** §7.3's "20 m service lane stays silent" can't hold with cross-track ≤ 25 m. The rule is implemented
  as written. Your call.
- **Contract choices to confirm:**
  - committed test drives use the export layout, not Parquet (CONTRACTS §9);
  - hazard IDs are deterministic;
  - one vote per drive even when the first crossing is neutral.
- **Untested here:**
  - real iOS audio and speech unlock, with a locked screen and over Bluetooth;
  - OSM tiles (the sandbox blocks them), so the base map is untested;
  - wake lock;
  - real GPS speed and heading;
  - the advised-speed digits measure ~23% of the viewport height against the ≥ 30% rule.
- **Bundle:** the web bundle is ~1.1 MB in one file (no code splitting).
- **CDK deviation:** the OAC grant allows any CloudFront distribution in the account (AWS-MIGRATION §4 updated).
- **Your decisions:**
  - the push to `overnight-1`: the session was provisioned for `claude/overnight-build-hs7ah1`, but `overnight-1` is
    what you asked for, and the push worked;
  - `LICENSE` is missing: choosing one is your call.
