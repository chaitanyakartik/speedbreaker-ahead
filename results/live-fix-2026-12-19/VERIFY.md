# Independent check of the live hf_frac fix (2026-12-19)

Branch `worktree-wf_e3a672bf-451-1` (HEAD cef1f71, base calib-live 5f65ef8). Checked read-only. Nothing was committed,
and the worktree is still clean apart from the untracked `web/node_modules` symlink.

**Verdict: sound, with caveats.** The change fixes how hf_frac is measured. It does not fit a threshold to these
drives. The fixer's numbers all reproduce. Precision now matches the offline rule's precision, false pops included,
and only one phone/mount has been tested.

## 1. Replays re-run from scratch

How it was run:
- `git archive HEAD web` was copied twice into the scratchpad.
- One copy had `web/src/lib/live.ts` replaced by the 5f65ef8 version ("before"). The other was left at HEAD ("after").
- `replay.test.ts` (HEAD) ran on all 3 drives, as `car` and as `bus`, with SBA_DATA_DIR set to the main `.sba-data`.

Results:
- **All 12 event JSONs are byte-for-byte equal (`evs`) to the fixer's `replay-before/` and `replay-after/`.**
- Running `score_live.py` on my outputs gives a table identical to `score_tables.md` (`diff` is empty).

Every RESULTS.md number below was confirmed from those outputs:

| claim | confirmed |
|---|---|
| 718Y car, MAIN: called 1/6 -> 6/6; pops 1 -> 10; no-tap 0 -> 3 (3 offline-flagged); 1 pop on a pothole tap | yes |
| 718Y car, all bands: pops 1 -> 13, 6 no-tap, all 6 offline-flagged | yes |
| Bus drive as car: MAIN 3/3 -> 3/3, all 5/7 -> 5/7, 5 pops all on taps | yes |
| Bus drive as bus: MAIN 2/3 -> 2/3, no-tap 0 -> 2 (0 offline-flagged) | yes |
| 703T: SLOW 0/4 -> 1/4, pops 0 -> 5 (2 no-tap, 2 pothole taps) | yes |
| 718Y as bus: MAIN no-tap 0 -> 8 (5 offline-flagged), called 5/6 | yes (in RESULTS, but **left out of the fixer's summary**) |
| Same events, times and hit_len before and after (only hf/kind change) | yes, all 6 replays |
| 660.5 tap hf 0.247 (cut 0.25) | yes (event 659.1 in replay-t0 terms) |
| live vs offline \|hf diff\|: 718Y MAIN median 0.247 -> 0.036, p90 0.358 -> 0.140; bus 0.090 -> 0.029; 703T 0.298 -> 0.018 | yes |
| pairs off by > 0.1: 6/43 (718Y), 9/48 (bus); in all but one, live reads lower than offline | yes |
| pothole? count 33 -> 17, 27 -> 22, 10 -> 6 | yes |
| phone client_log vs replay: 121/121 identical (718Y), 75/111 (bus), 45/48 (703T) | yes (checked by me, and by re-running checks.py) |
| offline at bus 394.1: hit_len 0.638 m (car wb) / 0.957 m (bus wb), hf 0.169; nothing within 2 s of 544.8 | yes (checks.py re-run) |

Small notes:
- RESULTS t_s values sit about 0.6 s later than replay `t0`-relative times. The reference point is different; nothing
  changes.
- The "live hf now agrees with offline" point at 394.1 compares the live event with an offline event whose t_e is about
  1.3 s earlier (0.234 vs 0.169). That pairing is loose. The overall attribution (trigger/hit_len, not hf) still holds:
  offline hit_len there is under 1 m, and the other spot has no offline event at all.

## 2. Diff review: is it a measurement fix or threshold fitting?

**It is a measurement fix.**
- The only logic change is the input to `hfFrac`. Before, it was the causal high-passed `y` at the raw rate. Now it is
  `offlineBand(hist, t0, t1)`, which mirrors `resample.py` + `filters.py` + `features.band_energy_frac`:
  - linear interpolation (offline: `np.interp`) onto a 50 Hz grid
  - median removed
  - Butterworth 4, 0.5-20 Hz, `sosfiltfilt`, padlen 27
  - rfft energy share above 8 Hz
- I regenerated the SOS and zi with scipy in `.venv`. They match to 15 digits, and the scipy `sosfiltfilt` fixture
  values match the test.
- LIVE_BREAKER_MAX_HF 0.25 was originally picked on **offline** hf (its own comment says so). The fix puts live on the
  scale its threshold came from. No threshold, trigger, window or hit_len changed.
- Signed live-minus-offline bias, all 95 paired events:
  - Near the cut (offline 0.15-0.35, n = 20) the median is -0.002, so there is no bias where decisions are made.
  - Offline < 0.15 (n = 13): +0.007.
  - Offline >= 0.35 (n = 62): -0.027. Sharp events read up to 0.26 low.
  - 5/95 cross the 0.25 cut differently from offline: 4 where live is stricter, 1 where it is looser.

Caveats:
- **Precision is now the offline rule's precision.**
  - 718Y main road: about 1 unexplained pop per km (3 no-tap + 1 on a pothole tap).
  - Offline flags 7 no-tap main spots there. Whether those are real unlabelled breakers is unproven.
  - The 0.25 cut is still in-sample from one bus drive.
  - 660.5 passes by a margin of 0.003.
- **The bus wheelbase is worse: 2 new no-tap MAIN pops.**
  - The fix exposes them; it does not cause them.
  - The real defect is the live trigger/hit_len. At 394.1, live hit_len is 3.56 m against 0.96 m offline.
  - That is still open.
- **Coverage is narrow.**
  - All 3 drives are the same Android Chrome phone, seat-mounted, about 60 Hz, uncalibrated (magnitude), app 0.1.0.
  - No dash or holder mount, no iOS, no calibrated (vertical) run, no 100-200 Hz device.
  - On a stiff mount with little energy above 20 Hz, old and new hf should be close, so the risk there is low.
  - On a higher-rate device, linear decimation to 50 Hz with no anti-alias filter folds energy above 25 Hz into the band.
    Offline does the same, so the two stay consistent, but neither is "clean".
- **Edge cases**:
  - No speed: `hit_len` stays null and breaker stays false. Unchanged.
  - Rate < 45 Hz: hf stays null and the length-only rule applies. Unchanged.
  - Fewer than 4 buffer points or fewer than 8 grid points: hf is null, so the length-only rule applies. That is more
    permissive, but needs a window under about 0.16 s, and windows are at least 1 s with pads.
  - Gaps: live interpolates linearly across a sensor dropout inside the 4 s buffer. Offline splits segments at gaps and
    zeroes them. A dropout inside a window would look smooth (low hf) live. This is a minor, new possible false-breaker
    path.
  - The window ends within about pad/gap of the buffer end, so its tail is filtered next to the odd-extension padding.
    Offline has real signal there. This is part of the residual scatter.
- **Hard-coding**: `offlineBand(rateHz)` accepts any rate, but `bandpass50` always uses the 50 Hz coefficients. Only the
  default is used today, and a test pins rate_hi_hz = 50. Nit.
- **Phone CPU**: runs once per closed event, not per sample.
  - Work: resample, 2 x 4 biquad passes over a buffer of about 4 s (200-500 samples), plus one sort for the median.
  - The naive DFT now runs on 50 Hz samples instead of about 60 Hz, so it costs a little less than before.
  - Negligible.

## 3. Tests (in the worktree)
- `cd web && npx vitest run`: 21 files passed, 1 skipped; 219 tests passed, 2 skipped. The skips are the replay (no
  `.sba-data` in the worktree).
- `npx tsc --noEmit -p .`: clean.
- The replays also passed their own sanity asserts in all 6 runs (2 per drive).
