# Live hf_frac fix: before vs after, replayed on the three drives (2026-12-19)

What changed: only how live.ts computes hf_frac (see DIAGNOSIS.md). The trigger, the windows, hit_len, the thresholds
(LIVE_BREAKER_MAX_HF 0.25, LIVE_POTHOLE_MIN_HF 0.35) and the notable rule are unchanged. Every replay has the same
events, at the same times, before and after. Only the hf_frac values and the kinds that follow from them change.

How it was run:
- `run_replay.sh <dir>` replays every drive through `web/src/lib/replay.test.ts`, uncalibrated as the phone was. Each
  drive is replayed twice: as `car` (what the app recorded; this reproduces the phone's own logged live events) and as
  `bus` (the bus wheelbase).
- `score_live.py replay-before replay-after` makes the tables. Full tables are in `score_tables.md`, raw events in
  `replay-*/`.
- Bands: median phone GPS speed over +-15 s. MAIN >= 20 km/h, MID 15-20, SLOW < 15.
- Matching follows tools/label_match.py: window tap-4 s..tap+1.5 s, one to one.
- "called breaker" means the tap is matched by a pop (a notable event, always kind breaker).
- "pops on no tap" is a pop matched to no tap.

## Headline: MAIN band (>= 20 km/h), drives replayed as recorded (`car`)

| drive | breaker taps | called breaker before | after | pops before | after | pops on no tap before | after | after: at a spot offline's rule also flags | pops on a pothole tap after |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| car 17:03 `01MA718Y...` | 6 | 1 | **6** | 1 | 10 | 0 | **3** | 3 of 3 | 1 |
| bus (tuned on) `01MA4MR9...` | 3 | 3 | **3** | 3 | 3 | 0 | **0** | - | 0 |
| car 16:43 `01MA703T...` (no main-road time) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | - | 0 |

All bands, as `car`:
- 17:03: 6/6 called (before 1/6). Pops 1 -> 13: 7 on taps, 6 on no tap. Every one of the 6 no-tap pops is within 2 s of
  an offline rule flag (hit_len >= 1 and hf < 0.25).
- Bus drive: 5/7 called before and after. 5 pops, all on taps, unchanged.
- 16:43 (all SLOW): breaker taps 0/4 -> 1/4. Pops 0 -> 5: 1 on a breaker tap, 2 on pothole taps, 2 on no tap.

## Where the new pops are (17:03, as car)

| t_s | band | km/h at event | hit_len m | hf before -> after | jolt_peak | on |
|---:|---|---:|---:|---|---:|---|
| 348.6 | MAIN | 35 | 1.28 | 0.439 -> 0.201 | 2.6 | no tap; offline flags it; drive-check "missed-breaker candidate" (69 m from a breaker tap on the 16:43 drive) |
| 506.7 | MAIN | 17 | 1.21 | 0.488 -> 0.181 | 3.3 | **pothole tap**, 4 m from a bus-drive breaker tap: the drive check's likely missed breaker |
| 522.8 | MAIN | 35 | 1.45 | 0.589 -> 0.208 | 2.5 | no tap; offline flags it (drive-check candidate) |
| 707.5 | MAIN | 41 | 1.13 | 0.470 -> 0.121 | 2.4 | no tap; offline flags it (drive-check candidate) |
| 151.1, 205.1, 249.1 | SLOW | 11-19 | 1.19-1.43 | 0.34-0.52 -> 0.08-0.19 | 1.8-3.3 | no tap; offline flags all three (slow-lane, out of scope) |

The six breaker taps (549.9, 660.5, 687.6, 723.8, 741.4, 774.2) are now popped with hf 0.081, **0.247**, 0.033, 0.101,
0.145 and 0.129.

**660.5 is a coin flip.** It reads 0.247 against the 0.25 cut (offline reads 0.232). Per-event scatter between live and
offline is up to about 0.03 on the other five. It is counted as caught, but with a margin of 0.003. Nothing (buffer, pad,
threshold) was adjusted to rescue it.

## False pops: what changed

| drive (vehicle) | pops on no tap, before -> after (all bands) | of those, at a spot offline's rule flags | MAIN band only |
|---|---|---|---|
| car 17:03 (car) | 0 -> 6 | 6 | 0 -> 3 (all 3 offline-flagged) |
| car 17:03 (bus) | 0 -> 11 | 7 | 0 -> 8 (5 offline-flagged) |
| bus drive (car, as recorded) | 0 -> 0 | - | 0 -> 0 |
| bus drive (bus wheelbase) | 0 -> 2 | 0 | **0 -> 2: WORSE** (t=394.1 s and 544.8 s, see below) |
| car 16:43 (car) | 0 -> 2 | 1 | 0 -> 0 (all SLOW) |
| car 16:43 (bus) | 0 -> 1 | 0 | 0 -> 0 |

What this means:
- The live pop-ups now behave like the offline breaker rule. On the car drive as recorded, every new no-tap pop is a spot
  the offline rule also flags. The drive check had already listed those spots as possible missed breakers.
- Offline flags 7 no-tap main-road spots on that drive; live now pops 3 of them.
- The trade-off is real. Pop-ups on the 17:03 main road went from 1 (on a tap) to 10: 6 on breaker taps, 1 on the likely
  missed breaker, 3 on no tap. That is about 1 unexplained pop per km on its 3.0 km of main road.
- The bus drive as recorded is unchanged.
- In the bus-wheelbase replay, the bus drive got worse: 2 new no-tap main-road pops. The hf fix is what let them
  through (hf 0.312 -> 0.234 and 0.295 -> 0.179). The offline detector was re-run with both wheelbases at those
  times (`checks.py`; the window listing is `tail_pairs.py`):
  - t=394.1: offline has an event at 392.76 s with hf 0.169, so the live hf now agrees with offline. Offline does not
    flag it because its hit_len is 0.64 m (car wheelbase) or 0.96 m (bus wheelbase), under 1 m. Live measures 3.56 m.
  - t=544.8: offline has no event at all within 2 s. The causal live trigger fires where the offline one does not.

  So these two pops come from the live trigger and hit_len differing from offline, not from a wrong hf. Before the
  fix, they were hidden by the over-reading hf. The drive replayed as recorded (`car`) is unchanged.
- No gate (jolt, speed, threshold) was added to remove these pops. It would have been picked from these same drives.

## Does live hf_frac now equal offline?
Live events are paired with the offline detection whose first trigger is within 0.5 s. The figures are |live hf -
offline hf|, replayed as car.

| drive | events paired | median before | median after | 90th pct before | 90th pct after |
|---|---:|---:|---:|---:|---:|
| car 17:03, MAIN | 38 | 0.247 | **0.036** | 0.358 | 0.140 |
| bus drive, MAIN | 31 | 0.090 | **0.029** | 0.137 | 0.122 |
| car 16:43, all | 4 | 0.298 | **0.018** | 0.335 | 0.022 |

The pairs still off by more than 0.1 were listed with both windows:
- 17:03: 6 of 43. 4 have window edges more than 0.2 s apart (0.38-1.41 s), from the live trigger and merge.
- Bus drive: 9 of 48. 6 have windows more than 0.2 s apart.
- The other 5 have the same window (within 0.1 s). All 5 are sharp events with offline hf 0.48-0.71, and live reads
  them 0.11-0.20 LOWER (e.g. 0.422 vs 0.626).
- The remaining causes in those 5 are the magnitude vs vertical axis and the 50 Hz grid phase. They were not separated
  here.
- None of the 5 sits near the 0.25 breaker cut. Live reading sharp events lower could, in principle, let a sharp bump
  pass as a breaker. On these drives it did not: every no-tap main-road pop on the car drive is offline-flagged too.

## Side effect on log-only kinds (not notable, not popped)
pothole? needs hf >= 0.35. It is now measured on the offline scale, so fewer events reach it (replayed as car):
- 17:03: 33 -> 17
- bus drive: 27 -> 22
- 16:43: 10 -> 6

pothole taps labelled pothole? changed as follows: 17:03 2 -> 0, bus 1 -> 1, 16:43 1 -> 0. pothole? does not pop, and
its 0.35 was also chosen on offline hf. It was not retuned.

## Tests
- `cd web && npx vitest run`: 21 files passed, 1 skipped (22); 219 tests passed, 2 skipped. The skips are the replay,
  which is skipped when the drive data folder is absent from the checkout.
- `npx tsc --noEmit -p .`: clean.
- No existing expectation had to change.
- Added: a check that LIVE_PARAMS bp_high_hz, bp_order and rate_hi_hz match default.json; `bandpass50` against a scipy
  `sosfiltfilt` fixture; a synthetic check that 25 Hz chatter no longer counts in hf_frac.
- The replay test now reads SBA_DATA_DIR, SBA_REPLAY_DRIVE, SBA_REPLAY_VEHICLE and SBA_REPLAY_OUT. Its "at least 2
  breakers" assert only applies to the bus drive.
