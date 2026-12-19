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
