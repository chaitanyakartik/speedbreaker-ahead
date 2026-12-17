# Morning brief: overnight build (Thu Dec 17 → Fri Dec 18)

> Your mid-night message "Important things" arrived with no text after it, so nothing from it was acted on. Tell me
> what it was and I'll pick it up.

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

Checked on a **fresh clone** of `overnight-1` at the end of the second session: `make setup`; `make test` (321 Python
passed, 1 skipped, which is the CDK chain test that `make synth-cdk` enables, where it passes; 115 web tests); `make prove`
(exit 0, writes nothing); `make synth-cdk`. `gitleaks` is clean over the tree and the full history.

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

## 1b. Second session (after you went to bed): what was added
All of it is on `overnight-1`, merged without squashing. Each agent's branch was merged and tested in turn.
Browser checks: `web/e2e/record.spec.mjs` (record → export), `upload.spec.mjs` (record → upload → processed), and
`demo.spec.mjs` (the desk demo speaks a warning within 2 clicks).

**Bugs found by an independent review of the first session's code, now fixed** (in `docs/LEARNINGS.md`):
1. **A page suspension mid-drive moved every detection.** iOS can stop the page clock while the screen is locked. In
   SIMULATED runs a 20 s pause moved detections by up to ~51 m. Fix: the clock fit is now piecewise, and the recorder
   logs a clock pair on hide.
2. **False bumps after every pull-away.** The noise background ignored the masks, so it read far too low after a stop.
   In SIMULATED stop-and-go this gave 10 false `bump_unknown` events, and gives 1 after the fix.
3. **Two-wheeler drives used car settings.** The phone writes `two_wheeler`, the params say `two-wheeler`.
4. **`make process` now prints the detector's warnings,** such as a clock step or `mount_moved`.

**A second review, of the newly added code, found more:**
5. **Labels after a page suspension were late by the whole pause.** The sync and label time axis now runs on wall time
   through the same piecewise clock. In a SIMULATED 20 s pause this went from 1 TP / 2 FP / 2 FN to 3 TP / 0 FP / 0 FN.
6. **freeze-fixture now crops positions only,** keeping speed and heading.
7. **ffmpeg now pads audio that starts late,** so offsets follow the video clock.
8. **A failed run now stores the error as text,** so the phone no longer shows "[object Object]".

**A third review, and a browser soak test of the real recorder code, found more:**
9. **`make rebuild` ignored new params.** It kept the detections from the last `make process`, so after
   `freeze-params` the map wouldn't follow. It now re-detects any drive made with other params, lists drives that
   aren't processed yet, and refuses (instead of publishing an empty pack) when nothing is processed.
10. **Finalise on the phone could lose a whole drive** if a write failed between two IndexedDB transactions. It is now
    one transaction. The privacy trim is applied once only, and the leave-page guard stays on while "Saving…".
11. **The warner could go silent** if iOS suspended audio. It now speaks instead and re-arms audio on the mute tap.
    A Stop during "Loading…" now sticks.
12. **In the 300 m privacy zones the detector held position and speed** from the nearest kept fix. In the soak,
    parked sync taps became detections 160 m off. Now speed comes from every fix and position is null there.
- **Browser proof, end to end** (`web/e2e/pulse.spec.mjs`): bumps injected into the real recorder in Chromium came out
  of `make process` as `breaker` detections, 0.3 m from the true position. 3/3 in a 3-minute run; 11/11 outside the
  privacy zones in a 13-minute soak (14 chunks, ~4 MB zip, Stop → zip saved in about 2.3 s; re-run on the final code: all pass, 0 unmatched detections).

**Five deploy blockers found with moto, fixed before any deploy:**
- Step Functions lost `drive_id` between Lambda steps.
- ApiRole was missing permissions.
- There was no scipy smoke function to invoke.
- DynamoDB 90 vs 90.0 changed the pack hash.
- A finished but unpolled run was marked "interrupted".

**New tools for Friday afternoon** (one lap, on the Mac):
```
make import-drive ZIP=~/Downloads/<id>.sba.zip && make process DRIVE=<id>
# once: draw one Polygon around the loop at geojson.io, save as data/route/route_polygon.geojson
make freeze-fixture DRIVE=<id>                       # crops GPS to the polygon -> data/drives/<id>/ (refuses SIMULATED)
brew install ffmpeg                                  # once
make sync DRIVE=<id> VIDEO=~/Movies/lap.mp4          # sync taps xcorr (SPEC §13.3) -> data/drives/<id>/sync.json
#   refused? add TAP=<video seconds of the first knuckle tap>, or nudge in the label page with [ and ]
make dev   # then open the URL printed by: make label DRIVE=<id>
#   open the dashcam file in the page (it never leaves the laptop), passcode, fwd/rev,
#   keys b p r o s (+1/2/3 rating), arrows step 0.1 s, space play, backspace undo; Save. Detections are never shown.
make prove DRIVE=<id>                                # prints this lap's TP/FP/FN; writes nothing
# BEFORE the first lap: cp data/split.example.json data/split.json, then fill in dev (D1 ids) and test by hand
# (the LEARNINGS line stays the record). make prove skips dev drives; make tune reads ONLY dev drives.
make tune                                            # D1 sweep of k_sigma / T_min / braking rule + suggested grade cuts
# copy sba/params/default.json to tuned.json, set the chosen values by hand, then:
make freeze-params PARAMS=tuned.json VERSION=p2-frozen   # prints the hash + the exact LEARNINGS line to paste
#   then set SBA_PARAMS=sba/params/frozen.json in .env, make rebuild (re-detects every drive made with other params), make prove
```
- **Uploader:** Upload works from My drives, with resume, retries and a passcode card. "Upload automatically" is OFF by
  default, so Friday still uses Export + AirDrop.
- **Sounds:** `make gen-audio` makes the beep, tick and chime WAVs, committed.
- **Voice fallback:** `make clips-local` renders the clips with macOS `say` if Polly is blocked.
- **AWS adapters:** S3, DynamoDB and Step Functions, tested on moto only. **No AWS calls were made.**
- **Your scripts:** `make smoke-aws`, `outputs-env`, `push-drives`, `parity`, `publish-static`, `voice-aws`,
  `web-deploy`. Each refuses to run without `AWS_PROFILE=winterhacks AWS_REGION=ap-south-1`.

**Tonight's first deploy** (you run all of it; AWS-MIGRATION §6):
```
aws ssm put-parameter --name /sba/write-passcode --type SecureString --value '<passcode>' --profile winterhacks
make smoke-aws
make test && make synth-cdk
cd infra && npx cdk diff --profile winterhacks
npx cdk deploy SbaStateful SbaCompute SbaWeb --profile winterhacks --require-approval broadening -c budgetEmail=<you>
cd .. && make outputs-env
make smoke-aws FN=<ScipySmokeFunction output>        # imports scipy.signal on the Lambda runtime
make web-build && make web-deploy                    # try: bash tools/web_deploy.sh --dry-run first
make clips-polly && make voice-aws
SBA_PUSH_PASSCODE=<passcode> make push-drives        # ONLY=<id> for single beats
make parity MODE=incremental                         # before any rebuild against DynamoDB
```

## 2. Start it on the laptop
Once: install `uv`, Node 22 and `ngrok` (`brew install uv node ngrok`), and log ngrok in with your authtoken. Then:
```
git fetch && git checkout overnight-1
make setup
cp .env.example .env
#   SBA_PORT_API=8731  SBA_PORT_WEB=8732  SBA_NGROK_DOMAIN=<your-free-dev-domain>.ngrok-free.app
#   SBA_WRITE_PASSCODE=<any string>  (needed by Upload and by Save on the /label page; Friday's drives travel by Export)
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

**After the laps:** export and import every lap, then `make process DRIVE=<id>` for each, **then** `make rebuild`
(it refuses if no drive has been processed yet). Then:
- `/map` on the laptop shows the pins.
- `/drive` on the phone, or `/demo` with a lap's `.sba.zip` dropped in, plays the warnings.

## 5. Not done, open questions and risks
- **Not built (later work packages):** Tier 1b (no ring, beeps in the warner, fog/night, service worker or Replay), the
  `rebuild UPTO=` beat checks on AWS, `reset-demo`.
- **Untested on real inputs:**
  - sync, on a real dashcam file (HEVC `.mov` playback in the label page, AAC priming, loud thumps near the taps);
  - `clips-local`, on a real Mac;
  - the S3 presigned PUT from Safari;
  - Step Functions running real Lambdas (moto can't).
- **Sync thresholds are untuned defaults** (5 Hz high-pass, 10 Hz envelope, 0.12-0.8 s tap gap). The double tap's own
  echo is not counted as the "next-best peak", or the 3× rule would refuse every clean double tap. See LEARNINGS.
- **`GET /v1/runs/{id}` on AWS** returns a `console_url` containing the account ID. Decide whether to drop it.
- **Review items left for you** (LEARNINGS, "NOT changed"):
  - level 0 when there are too few still samples;
  - `mount_moved` drives still create passes;
  - the continuity check is stricter than §10.1;
  - the warner re-arms a hazard after 400 m.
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
- **Not built on purpose:** the `make prove` pre-push hook (SPEC §13.6). A hook that fails on your Mac at 06:00 costs
  more than it buys; add it once `data/expected.json` exists.
- **CDK deviation:** the OAC grant allows any CloudFront distribution in the account (AWS-MIGRATION §4 updated).
- **Your decisions:**
  - the push to `overnight-1`: the session was provisioned for `claude/overnight-build-hs7ah1`, but `overnight-1` is
    what you asked for, and the push worked;
  - `LICENSE` is missing: choosing one is your call.
