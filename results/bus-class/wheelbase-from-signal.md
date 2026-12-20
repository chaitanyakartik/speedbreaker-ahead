# Bus wheelbase from its own IMU (drive 01MA4MR9ZJW8WVYA7GN37P348P): NOT measurable from this drive

Read-only. Data: `derived/.../imu50.npz` (a_v_hp = gravity-aligned high-passed vertical, 50 Hz, epoch ms; speed_mps), GPS
speed from raw chunks via `tools/label_match.speed_at`, taps via `label_match.mono_to_epoch`, raw-chunk gyro for one pitch attempt.
Scripts: `wb.py` (first pass), `wb2.py` (clusters), `wb3.py` (tests), `gyro.py`, all in this folder.

## Verdict
No tap shows a clear front-axle/rear-axle double hit. Every lag the data offers is the bus body ringing at about 1.2 Hz
(period about 0.82 s), not the axle spacing:
- **The lag does not scale with speed.** A wheelbase needs dt = wb/v. Over the 6 valid taps (10.3 to 17.4 km/h) dt is
  0.74 to 1.06 s, with corr(dt, 1/v) = **0.00**. The constant-dt fit (rms 0.110 s) beats the wb/v fit (rms 0.175 s, wb 2.87 m).
  So the resulting "wb" just tracks speed: 2.1 m at 10.3 km/h, 4.0 m at 17.4 km/h.
- **The lag stacks in time, not in distance.** The time-domain autocorrelation, averaged over 6 taps, peaks at **0.82 s
  (0.43)** with harmonics at 1.60 s and 2.42 s, which is a resonance. The distance-domain stack (signal resampled on
  ∫speed dt) has only a weak mean peak at 4.0 m (0.25), and the per-tap peaks are spread over 2.25 to 3.8 m.
- **Nothing shows up where a bus wheelbase would be.** Searching 0.85 to 2.4 s from the main hit (a 4 to 7 m wheelbase at
  these speeds, window tap-6 to tap+4 s), only 1 of 6 taps has a candidate that rises above the ring-down (tap 2, dt 1.0 s,
  which equals the ring period).
- **Pass 1's ~0.4 s "pairs"** are the down and up lobes of ONE hit after rectification: half the 0.82 s ring period.
- **Gyro (one attempt).** The rotation rate perpendicular to gravity has no dominant pitch axis (PC2/PC1 singular values
  0.50 to 0.81). Each breaker gives one bipolar burst plus ringing, with no separated, sign-flipped pitch pair. Stopped there.
- Likely cause: the phone lay on a seat, which damps and smears the hits, and the bus body's own bounce mode dominates the
  2 to 3 s after the first axle. The second axle's input is buried in that ringing.

**Plausible estimates: 0. Median/spread: none.** The 2 to 4 m numbers below are listed only to show they are artefacts.
Do not use them as the bus's wheelbase.

## Per tap (breaker taps; v = GPS at the tap)
| tap | t (s from start) | v km/h | pass-1 dt (rectified env) | cluster dt s | "wb" = v·dt m | bus-range search (0.85-2.4 s) | confidence |
|---|---|---|---|---|---|---|---|
| 1 | 519 | 14.0 | 0.42 | 0.76 | 2.96 | best 2.24 s, ratio 0.29, below ring: none | ambiguous (single hit + ring) |
| 2 | 569 | 12.6 | 0.34 | 1.06 | 3.72 | 1.00 s, ratio 0.65 (= ring period) | ambiguous (two hits ~ ring period) |
| 3 | 704 | 17.4 | 0.80 | 0.82 | 3.96 | 1.10 s, ratio 0.46, prominence 0.07 | ambiguous (two similar dips 0.8 s apart; could be a double strip) |
| 4 | 732 | 12.5 | 0.42 | 0.78 | 2.71 | 1.04 s, ratio 0.28 | ambiguous (hit 2 is the rebound shoulder) |
| 5 | 795 | 4.6 | 3.98 | 0.84 | 1.08 | — | **rejected** (< 8 km/h, weak) |
| 6 | 993 | 10.3 | 0.44 | 0.74 | 2.12 | 2.18 s, ratio 0.42, prominence 0.21 | ambiguous |
| 7 | 1042 | 10.9 | 0.36 | 0.90 | 2.72 | 0.86 s, ratio 0.64, prominence 0.13 | ambiguous |

Ratio = the candidate's 0.5 s peak-to-peak divided by the main hit's. "Clear" needs ratio ≥ 0.5, prominence ≥ 0.25 and
≥ 1.5× (4σ background); only tap 2 passes, and its lag equals the ring period. A first-pass template cross-correlation
(locally z-scored) scored about 0.98 on every oscillation, so it was uninformative and is not used.

## What would make it measurable
A phone fixed to the floor or a rigid frame (not a seat cushion), or the phone over the front axle; more breaker crossings
at a spread of speeds (so dt ∝ 1/v can be tested); or a known-spaced pair of bumps for calibration.

## Files (this folder)
`tap{1..7}.png` (pass 1: signal, envelope, autocorrelation), `tap{1..7}_cluster.png` (pass 2),
`search_bus_range.png`, `stack_distance_vs_time.png`, `gyro_pitch.png`, `rows.json`, `rows_cluster.json`, `tests.json`.
