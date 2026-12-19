# Why the live detector's hf_frac was higher than offline on main-road breakers (2026-12-19)

Drive: car 17:03, `01MA718YETNJ2XJTDP5GCSD9MW` (phone on the seat, uncalibrated, so live used the magnitude |a| - g).
Reproduce: `diag.py` in this folder (`.venv/bin/python results/live-fix-2026-12-19/diag.py <drive> replay-before/<drive>.car.json`),
raw output in `diag-01MA718YETNJ2XJTDP5GCSD9MW.json`. The live events come from the replay harness
(`web/src/lib/replay.test.ts`). On this drive the replay reproduces the phone exactly: the phone's `client_log` holds
121 live events, and all 121 have the same t, hf_frac and kind in the replay. The Python re-implementation of the live
chain gives the same hf_frac as those events to 3 decimals (L0 column). The re-run offline chain gives exactly
detections.json's hf_frac (OFF column).

The other two drives reproduce less exactly:
- Bus drive: 111/111 events at the same times, 75 with identical hf and kind. The rest differ slightly (for example
  0.532 vs 0.618). It was recorded by an earlier live.ts.
- 16:43 drive: 47 replay events vs 48 logged. 3 logged slow events are not in the replay; 45 are identical.

## Root cause, in two lines
The live chain has a high-pass only, with no top edge. Offline hf_frac is computed on the 0.5-20 Hz zero-phase band of a
50 Hz resample. On this seat-mounted phone, 9-25 % of a breaker window's energy is above 20 Hz. Live counted that
energy as "sharp", so smooth breakers read hf 0.26-0.43, above the 0.25 cut, and stayed silent. Where the >20 Hz energy
comes from (seat, engine, phone) was not tested.

## What each step does to hf_frac (the six main-band breaker taps)

Each column changes one thing, walking from the live chain (L0) to the offline one (OFF). All columns except OFF use
the LIVE event's window: start - 0.5 s to end + 0.5 s.

| tap t_s | km/h (median +-15 s) | live window s (n samples, fs) | offline window s (n @ 50 Hz) | L0 live (logged) | L1 vertical instead of magnitude | L0 on the offline window | energy above 20 Hz in L0 | L2 L0 + causal 20 Hz low-pass | L5 magnitude, offline zero-phase 0.5-20 band, 60 Hz | L6 L5 on 50 Hz resample | L4 offline a_hp (vertical) | OFF offline |
|---:|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 549.9 | 30.6 | 549.73-552.23 (148, 59.2 Hz) | 549.72-552.28 (129) | 0.393 | 0.411 | 0.395 | 0.248 | 0.180 | 0.125 | 0.085 | 0.089 | 0.092 |
| 660.5 | 25.2 | 659.15-662.43 (193, 59.1) | 659.64-662.42 (140) | 0.433 | 0.438 | 0.427 | 0.183 | 0.294 | 0.253 | 0.241 | 0.238 | 0.232 |
| 687.7 | 31.4 | 685.74-688.73 (177, 59.3) | 686.52-688.62 (106) | 0.146 | 0.154 | 0.109 | 0.086 | 0.070 | 0.051 | 0.033 | 0.033 | 0.024 |
| 723.8 | 20.8 | 722.42-724.67 (133, 58.7) | 722.52-724.26 (88) | 0.257 | 0.247 | 0.206 | 0.086 | 0.157 | 0.114 | 0.102 | 0.095 | 0.080 |
| 741.4 | 22.5 | 739.72-742.29 (152, 59.2) | 739.54-742.30 (139) | 0.410 | 0.412 | 0.419 | 0.189 | 0.271 | 0.227 | 0.185 | 0.187 | 0.189 |
| 774.2 | 27.9 | 773.32-775.92 (154, 58.9) | 773.32-776.04 (137) | 0.373 | 0.387 | 0.371 | 0.222 | 0.179 | 0.144 | 0.114 | 0.118 | 0.122 |

Live hit_len on these six events was 1.33, 1.85, 1.37, 1.44, 1.92 and 1.78 m. That passes the 1 m length test, so only hf failed.

## Reading the ladder, candidate by candidate
- **Signal, magnitude vs gravity-aligned vertical:** not the cause. L1 is within 0.02 of L0 on every tap. L6 (magnitude)
  is within 0.01 of L4 (vertical) after the same filter.
- **Window, padding or neighbouring bumps:** not the cause. The live and offline windows start and end within about
  0.5 s of each other. Putting the live signal on the offline window (column 3) changes hf by 0.00-0.05, and it stays
  far above offline.
- **fs, or a naive DFT vs an rfft:** not the cause. The naive DFT on the 50 Hz grid gives the offline number to 4 decimals
  (L4 vs OFF differ only by window).
- **High-pass, causal 2 x one-pole vs Butterworth:** not separated on its own. It is folded into the L2 -> L5 step,
  which also changes the top edge. It cannot be the main cause, because the top edge alone (L2) already removes half
  of the excess.
- **Top of the band (hf_hz cutoff is the same 8 Hz; what differs is everything above 20 Hz): this is the cause.**
  Offline band-passes 0.5-20 Hz (`filters.bp_high_hz`). Live had no low-pass at all, so the 20-30 Hz content of a
  ~60 Hz stream stayed in. On these taps that content is 9-25 % of the window's energy (column "energy above 20 Hz").
  The steps that close the gap:
  1. A causal 20 Hz low-pass (L2) removes roughly half of the excess.
  2. The offline zero-phase band itself (L5) removes most of the rest. A 4th-order Butterworth run forward and
     backward has the squared response, so it rolls off steeply from about 14 Hz up.
  3. Resampling to 50 Hz by linear interpolation (L6), as offline does, removes the last 0.01-0.04. Linear
     interpolation is a mild low-pass of its own.

  After these three steps L6 matches offline to within 0.02 on all six.

## About the "0.26-0.91" in the drive-check report
Not reconciled exactly. The phone-logged live events inside the six tap windows were read from the drive check's own
`raw-01MA718Y...json`:
- The events matched to the taps read 0.146-0.433 (the L0 column).
- One other event sits in a tap window: an unmatched neighbour at t=685.46 s with hit_len 0.51 m and hf 0.932.
- No event reads 0.91.

So the report's upper end most likely came from that neighbour, but this was not confirmed. The matched event at 687.6
(hf 0.146) was the one breaker the phone did pop.

## Fix chosen (implemented in web/src/lib/live.ts)
When an event closes, the detector now takes its buffered raw signal, from the start of the history buffer to now
(already kept for the window plus at least 4 s before). It resamples that signal linearly to the 50 Hz grid, removes
the median, and runs the offline 4th-order Butterworth 0.5-20 Hz band forward and backward. That is scipy's sosfiltfilt
with padlen 27, the coefficients hard-coded and checked against a scipy fixture. It then computes hf_frac on the event
window exactly as before.

The trigger, the window, hit_len and every threshold are unchanged. The 0.25 cut was picked on OFFLINE hf_frac values
on the bus drive, so this puts the live number back on the scale the cut was chosen on. Cost: about 4 s of samples x
4 biquads x 2 passes, plus the existing DFT, once per closed event.
