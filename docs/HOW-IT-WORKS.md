# How it works

From a phone in a holder to a spoken warning on the next car, step by step. The design spec for each step is in
[SPEC.md](SPEC.md) (§7 warning engine, §8 detector, §10 trust); this page points at the code.

## 1. Record (phone)
- The PWA reads `devicemotion` (accelerometer + gyroscope) and the GPS watch, and writes gzip chunks to IndexedDB so
  nothing is lost if the page reloads. Files: `web/src/lib/sensors.ts`, `web/src/lib/gps.ts`, `web/src/lib/recorder.ts`.
- A passenger can tap "breaker" or "pothole" while driving. Those taps are the labels used for every result:
  `web/src/pages/record.tsx`, `web/src/lib/labelsync.ts`.
- The screen shows a red banner when GPS is denied, blurred or stalled (`gpsProblem` in `web/src/lib/gps.ts`).

## 2. Upload
- `web/src/lib/uploader.ts`: `PUT /v1/drives/{id}` (drive metadata), then each chunk goes to S3 by a presigned PUT URL,
  then `POST /v1/drives/{id}/complete`. Resumable and idempotent.
- The API (`sba/api/routes.py`, served by `sba/api/lambda_http.py` on Lambda) starts the pipeline through the workflow
  port (`sba/adapters/aws/sfn_workflow.py` on AWS, an in-process runner locally).

## 3. Pipeline (Step Functions on AWS, the same Python locally)
Steps Detect -> Merge -> Publish -> Finish, defined in `sba/pipeline/definition.py` and `sba/pipeline/steps.py`, wired
into Lambda by `sba/lambdas.py` and `infra/stacks/compute_stack.py`. Steps pass storage keys, never sample arrays.

## 4. Detector (`sba/core/detect/`, entry point `run.py`)
1. **Clocks and resampling.** Phone timestamps are aligned to one clock and the IMU is resampled to 50 Hz
   (`clocks.py`, `resample.py`).
2. **Orientation to gravity.** The gravity direction is estimated in the phone's axes, so "vertical" is right however
   the phone is mounted (`orient.py`).
3. **Band-pass.** Vertical acceleration is filtered 0.5-20 Hz, zero-phase Butterworth: removes gravity drift and engine
   buzz (`filters.py`).
4. **Adaptive threshold.** The background vibration is 1.4826 x the median absolute deviation over the trailing 30 s.
   Threshold = max(1.2 m/s^2, 4 x background) x a per-vehicle factor (car 1.0, bus 1.0, auto 1.2, two-wheeler 1.5),
   x1.5 while turning (`events.py`, SPEC §8.6).
5. **Event windows by wheelbase and speed.** Triggers closer than max(0.6 s, 1.3 x wheelbase / speed) merge, so the
   front-axle and rear-axle hits stay one event. Longer than 3 s is a rough stretch, never a hazard (`events.py`).
6. **Features** (`features.py`):
   - `hit_len_m`: how long the first hit lasts, times speed = its apparent length along the road. A breaker is long.
   - `hf_frac`: share of the energy above 8 Hz. A breaker is smooth (low), a sharp edge is high.
   - `jolt_peak`: the strongest jolt in the window.
7. **Masks** (`masks.py`): below 8 km/h nothing is detected (doors, parking); turning raises the threshold; hard braking
   or accelerating is kept only if the jolt has real high-frequency content (a braking dive is slow).
8. **Classify** (`classify.py`). The calibrated map rule: **breaker if hit_len_m >= 0.8 m, hf_frac < 0.25 and
   jolt_peak >= 2.5 m/s^2** (`sba/params/default.json`; how it was chosen:
   [results/calibration-2026-12-19/RESULTS.md](../results/calibration-2026-12-19/RESULTS.md)). Everything else is a
   bump, a rough stretch or a rumble strip. The offline detector has no pothole class yet.
9. **Model score.** A small logistic-regression model also scores every bump (`ml_p`, `sba/core/detect/ml.py`). It does not gate the map; its
   held-out numbers are in [results/ml-2026-12-20/RESULTS.md](../results/ml-2026-12-20/RESULTS.md).

## 5. Merge across drives and confirmation
- Detections are clustered by place (geohash cells) and travel direction: `sba/core/geo/cluster.py`,
  `sba/core/geo/direction.py`.
- Each pass over a spot, with or without a hit, is a pass record (`sba/core/trust/passes.py`). A count with time decay
  sets the state: candidate -> unconfirmed ("possible") -> confirmed, and fading or retired when later drives stop
  seeing it (`sba/core/trust/count.py`, `fold.py`; SPEC §10).
- Severity and advised speed come from a table over the passes (`sba/core/severity/table.py`, SPEC §11).

## 6. Pack
`sba/core/pack.py` writes one JSON "pack" of every active hazard that is not retired, with its trust state, position,
heading and severity; the phone decides from the state how to warn. It is stored in S3 and served at `/packs/blr/latest.json`. Phones cache it, so warnings work
offline (`web/src/lib/pack.ts`).

## 7. Warning engine (phone)
- **Ahead test** (`web/src/lib/ahead.ts`, mirror of `sba/core/ahead.py`, shared test vectors in `tests/vectors/`): a
  breaker is "ahead" if it is within 350 m along your path, within 25 m sideways, and its heading is within 45 degrees of
  yours.
- **Timing by speed** (`web/src/lib/timing.ts`): required distance = speed x (reaction 1.5 s + clip 3 s + GPS 1 s) +
  braking distance at 2 m/s^2 + 10 m margin. The first call fires at the smallest of 100 / 150 / 200 / 300 m that covers
  it, with a reminder closer in.
- **Speech** (`web/src/lib/warner.ts`, `voice.ts`, `audio.ts`): the warner is pure (fixes in, screen state + clips out).

## 8. Live detector on the phone
`web/src/lib/live.ts` runs a causal copy of the detector while you drive (the Live map). It calibrates on 10-20 s of
flat road, triggers with a one-pole high-pass, and when an event closes computes `hf_frac` the offline way (buffered raw,
resampled to 50 Hz, zero-phase 0.5-20 Hz). Its thresholds are the older rule (hit_len >= 1.0 m, hf < 0.25, no jolt
cut), so it raises more false alarms than the map. It also labels sharp jolts "pothole?" (hf_frac >= 0.35, an
untested guess from one drive); these never reach the shared map. The offline pipeline stays the record.
Why the live hf was fixed: [results/live-fix-2026-12-19/](../results/live-fix-2026-12-19/RESULTS.md).

## 9. Other features
- **Navigate** (`sba/core/navigate.py`, `web/src/pages/navigate.tsx`; CONTRACTS §15): routes from Amazon Location
  Routes, scored by time + breakers on the driven part + road quality. **Road quality is SIMULATED**
  (`sba/sim/road_quality.py`); the UI says so.
- **Crash countdown** (`web/src/lib/crash.ts`, `crashsession.ts`): impact + tumble / orientation change / sudden stop
  -> 30 s countdown -> one best-effort POST of time and location to the backend. No SMS, no contacts.
