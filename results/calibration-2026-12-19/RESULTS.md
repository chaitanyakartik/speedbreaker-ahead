# Breaker-rule calibration, leave one drive out (2026-12-19)

The protocol was fixed before any fitting: `PROTOCOL.md`. To re-run: `python3 -I results/calibration-2026-12-19/calibrate.py`.
That writes `results.json` and `tables.md`. The live replays are in `live-replay/`. They come from
`web/src/lib/replay.test.ts` in worktree `wf_e3a672bf-451-1` (commit cef1f71), with each drive replayed as recorded (`car`).

## In plain words (for a judge)
1. We labelled 4 drives by hand: a passenger tapped "breaker" or "pothole" at each one. That gives 18 breaker taps,
   10 of them on main roads (>= 20 km/h), over 6.5 km of main road. The 17:38 video drive was never used here. It has
   no taps, so it is a pure test of the live map and gives no accuracy number.
2. Honest test: we tuned the rule on 3 drives and scored it on the 4th, then rotated through all 4. On main roads it
   found 9 of 10 breakers (recall 90%), and 9 of 11 alerts were real (precision 82%), F1 0.86. That is 0.31 false
   alarms per km.
3. Tuning matters. We compared the two rules on the same 3 non-bus drives. The old rule (picked on the bus drive)
   gets F1 0.57 on main roads, with 8 false alarms in 4.0 km (2.0 per km). The held-out-tuned rule gets F1 0.80,
   with 2 false alarms (0.5 per km). Over all 4 drives the figures are 0.67 for the old rule and 0.86 for the new
   one. The whole gain comes from the 17:03 drive, where false alarms dropped from 8 to 2.
4. The live phone detector still has the old thresholds. 3 of the 4 drives were used to build the live fix, so its
   pooled score is optimistic: 9 of 10 main-road breakers, 5 false pops (F1 0.75). On the one fresh drive (17:31) it
   got 0 of 1, with 1 false pop. That pop fired 5.6 s before the tap, just outside the matching window.
5. These figures rest on only 10 main-road breakers, so one breaker moves recall by 10 points. More labelled drives
   will narrow that error. Slow, crowded streets (< 20 km/h) are harder for now: F1 0.62 over all speeds.

## Caveats (read before quoting)
- Small n: 10 MAIN breaker taps (bus 3, 16:43 0, 17:03 6, 17:31 1). Every percentage is shown with its counts.
- The 16:43 drive has no main-road time, so in MAIN it can only contribute FPs, and it contributed none.
- The current rule's row for the bus drive is in-sample, because the rule was picked there. The final all-4 fit is
  in-sample by construction. Only the LODO pooled numbers are out-of-sample.
- Live: the live fix was developed against the bus, 16:43 and 17:03 drives. Only 17:31 is fresh for live, and its
  one main-road breaker tap is a miss. The pop fired 5.6 s before the tap, outside the 4 s window, so it counts as
  1 FP plus 1 FN.
- The 17:31 MAIN breaker tap is 26 s into the drive, at 13 km/h on the event itself. Its +-15 s median is >= 20, so
  it counts as MAIN. Offline it reads hit_len 0.85 m, hf 0.217, jolt 2.71. The final fit (L 0.8, J 2.5) catches it.
  The fold that held 17:31 out had chosen L 1.2 / J 3 and missed it.
- Ties are wide (6-12 grid points tie at the best training F1). The protocol tie order (current rule, then larger J),
  then larger L, then smaller Hc picks among them.
- Labels are used as recorded. Some FPs sit on pothole taps (counted separately), and the earlier drive check flags
  some no-tap FPs on 17:03 as possible missed breakers. No relabelling was done.

- Tie sensitivity: across ALL grid points tied on training F1, pooled MAIN F1 would range from 0.58 to 0.86. The
  low end needs a lower J, which the protocol's own tie-break (prefer larger J) excludes. Among the ties left after
  that rule, every fold has exactly one test outcome. So the extra L/Hc keys below change nothing, and 0.86 follows
  from the protocol alone.
- Matching variant: the protocol could also mean "match breaker taps only, then tag leftover FPs that sit in a
  pothole-tap window". With that reading (`calibrate.py --breaker-only`, giving `tables-breaker-only.md` and
  `results-breaker-only.json`), every MAIN count is identical. ALL changes only through 16:43, where pothole taps no
  longer take detections from nearby breaker taps. Under that variant, pooled LODO ALL goes from 12/9/6 (F1 0.62) to
  14/7/4 (F1 0.72), and the current rule's all-4 ALL goes from 0.50 to 0.58. Main tables use the joint matching.
- Folds and the final rule: the bus, 16:43 and 17:03 folds each picked exactly the final shipped rule (L 0.8,
  Hc 0.25, J 2.5) without seeing their test drive. Only the 17:31 fold picked differently (L 1.2, J 3).

## Implementation choices (fixed in calibrate.py before any result was seen)
- One clock (drive mono ms). Offline detection epoch -> mono via the nearest clock pair. GPS uses t_recv_mono_ms.
- Matching follows the results/live-fix-2026-12-19/score_live.py convention. Breaker and pothole taps, in time order,
  each take the unused positive event in [tap-4 s, tap+1.5 s] that is nearest to tap-1 s. Matching runs once per drive
  and bands are assigned afterwards. TP/FN take the tap's band and FP takes the event's band.
- Null hit_len/hf means not a breaker. No event lacked GPS (0 in the no-GPS band).
- MAIN km = GPS speed x dt over consecutive samples (gap <= 5 s), both in band MAIN.
- Self-check: the 17:03 live replay reproduces the live-fix RESULTS.md figures. MAIN: 6/6 taps, 10 pops, 3 on no tap,
  1 on a pothole tap, 2.96 km. ALL: 13 pops.

## Drives

| drive | name | breaker taps MAIN / SLOW / no-GPS | pothole taps | MAIN km | offline dets (no-GPS band) |
|---|---|---|---:|---:|---|
| `01MA4MR9` | bus 20.6 min (recorded as car) | 3 / 4 / 0 | 10 | 2.55 | 66 (0) |
| `01MA703T` | car 16:43 | 0 / 4 / 0 | 11 | 0.00 | 29 (0) |
| `01MA718Y` | car 17:03 | 6 / 0 / 0 | 6 | 2.96 | 64 (0) |
| `01MA72TV` | car 17:31 | 1 / 0 / 0 | 2 | 1.03 | 39 (0) |

## Leave-one-drive-out folds

| test drive | trained on | chosen L / Hc / J | train MAIN F1 | tied grid points | test MAIN TP/FP/FN | test ALL TP/FP/FN |
|---|---|---|---:|---:|---|---|
| bus 20.6 min (recorded as car) | car 16:43, car 17:03, car 17:31 | 0.8 / 0.25 / 2.5 | 0.875 | 6 | 3/0/0 | 6/0/1 |
| car 16:43 | bus 20.6 min, car 17:03, car 17:31 | 0.8 / 0.25 / 2.5 | 0.909 | 6 | 0/0/0 | 0/6/4 |
| car 17:03 | bus 20.6 min, car 16:43, car 17:31 | 0.8 / 0.25 / 2.5 | 1.000 | 12 | 6/2/0 | 6/3/0 |
| car 17:31 | bus 20.6 min, car 16:43, car 17:03 | 1.2 / 0.25 / 3 | 0.947 | 12 | 0/0/1 | 0/0/1 |

Tied-set spread (reporting only; selection frozen). Test MAIN TP/FP/FN across each fold's tied grid points: bus 20.6 min (recorded as car): 3/0/0; car 16:43: 0/0/0; car 17:03: 6/2/0, 6/5/0, 6/9/0, 6/10/0, 6/12/0; car 17:31: 0/0/1. Pooled MAIN F1 over all tie combinations: 0.58 to 0.86. Restricted to the ties left after the protocol's own tie-break (larger J), test MAIN TP/FP/FN per fold: bus 20.6 min (recorded as car): 3/0/0; car 16:43: 0/0/0; car 17:03: 6/2/0; car 17:31: 0/0/1 (one outcome each = the extra L/Hc keys change nothing).

## Pooled leave-one-drive-out (each drive scored by a rule fitted without it)

| band | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| MAIN (>= 20 km/h) | 9 | 2 (1 on pothole tap) | 1 | 0.82 | 0.90 | 0.86 |
| ALL | 12 | 9 (4 on pothole tap) | 6 | 0.57 | 0.67 | 0.62 |
| MAIN, 3 non-bus drives only (same set as the current-rule 'unseen' row) | 6 | 2 (1 on pothole tap) | 1 | 0.75 | 0.86 | 0.80 |

False alarms on MAIN: 2 over 6.54 km = 0.31 per km.

## Current rule (L 1.0, Hc 0.25, J 0; picked on the bus drive only) per drive

| drive | MAIN TP/FP/FN | MAIN FP on pothole tap | ALL TP/FP/FN | ALL FP on pothole tap | note |
|---|---|---:|---|---:|---|
| bus 20.6 min (recorded as car) | 3/0/0 | 0 | 6/1/1 | 1 | in-sample (rule picked here) |
| car 16:43 | 0/0/0 | 0 | 0/4/4 | 2 | not used to pick |
| car 17:03 | 6/8/0 | 1 | 6/12/0 | 2 | not used to pick |
| car 17:31 | 0/0/1 | 0 | 0/1/1 | 0 | not used to pick |

| current rule pooled | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| 3 drives it was not picked on, MAIN | 6 | 8 (1 on pothole tap) | 1 | 0.43 | 0.86 | 0.57 |
| 3 drives it was not picked on, ALL | 6 | 17 (4 on pothole tap) | 5 | 0.26 | 0.55 | 0.35 |
| all 4 drives, MAIN | 9 | 8 (1 on pothole tap) | 1 | 0.53 | 0.90 | 0.67 |
| all 4 drives, ALL | 12 | 18 (5 on pothole tap) | 6 | 0.40 | 0.67 | 0.50 |

Current rule false alarms on MAIN: all 4 drives 8/6.54 km = 1.22 per km; 3 unseen drives 8/3.99 km = 2.01 per km.

## Final fit on all 4 drives (for shipping; IN-SAMPLE numbers)

Chosen: L 0.8, Hc 0.25, J 2.5 (6 grid points tie at MAIN F1 0.909).

| band | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| MAIN | 10 | 2 (1 on pothole tap) | 0 | 0.83 | 1.00 | 0.91 |
| ALL | 13 | 10 (4 on pothole tap) | 5 | 0.57 | 0.72 | 0.63 |

## Live detector (fixed live.ts, current thresholds, replayed as recorded), pops scored

| drive | MAIN TP/FP/FN | MAIN FP on pothole tap | MAIN pops | ALL TP/FP/FN | ALL FP on pothole tap | ALL pops | note |
|---|---|---:|---:|---|---:|---:|---|
| bus 20.6 min (recorded as car) | 3/0/0 | 0 | 3 | 5/0/2 | 0 | 5 | used while developing the live fix |
| car 16:43 | 0/0/0 | 0 | 0 | 1/4/3 | 2 | 5 | used while developing the live fix |
| car 17:03 | 6/4/0 | 1 | 10 | 6/7/0 | 1 | 13 | used while developing the live fix |
| car 17:31 | 0/1/1 | 0 | 1 | 0/2/1 | 0 | 2 | fresh (not used in the live fix) |

| live pooled | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| MAIN | 9 | 5 (1 on pothole tap) | 1 | 0.64 | 0.90 | 0.75 |
| ALL | 12 | 13 (3 on pothole tap) | 6 | 0.48 | 0.67 | 0.56 |

Live false alarms on MAIN: 5/6.54 km = 0.76 per km.

LODO false alarms on MAIN, 3 non-bus drives: 2/3.99 km = 0.50 per km.
