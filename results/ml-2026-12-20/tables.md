Candidates: 198 detections, 14 matched to a breaker tap (label 1).

## Folds (model)

| test drive | L2 | threshold | test MAIN TP/FP/FN | test ALL TP/FP/FN | rule fold MAIN TP/FP/FN |
|---|---:|---:|---|---|---|
| bus 20.6 min (recorded as car) | 1.0 | 0.1 | 2/0/1 | 4/0/3 | 3/0/0 |
| car 16:43 | 0.3 | 0.2 | 0/0/0 | 0/2/4 | 0/0/0 |
| car 17:03 | 1.0 | 0.15 | 1/0/5 | 1/0/5 | 6/2/0 |
| car 17:31 | 0.03 | 0.3 | 0/0/1 | 0/0/1 | 0/0/1 |

## Pooled leave-one-drive-out

| arm, band | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| rule, MAIN | 9 | 2 (1 on pothole tap) | 1 | 0.82 | 0.90 | 0.86 |
| ML model, MAIN | 3 | 0 (0 on pothole tap) | 7 | 1.00 | 0.30 | 0.46 |
| rule, ALL | 12 | 9 (4 on pothole tap) | 6 | 0.57 | 0.67 | 0.62 |
| ML model, ALL | 5 | 2 (2 on pothole tap) | 13 | 0.71 | 0.28 | 0.40 |

False alarms per MAIN km (6.54 km): rule 0.31, ML model 0.00.

## Final model (all 4 drives; IN-SAMPLE)

L2 0.1 (inner pooled MAIN F1 by L2: 0.01: 0.67, 0.03: 0.95, 0.1: 0.95, 0.3: 0.80, 1.0: 0.46), threshold 0.2.

| band | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| MAIN | 9 | 1 (1 on pothole tap) | 1 | 0.90 | 0.90 | 0.90 |
| ALL | 12 | 4 (3 on pothole tap) | 6 | 0.75 | 0.67 | 0.71 |

Weights (standardised): hit_len_m +0.417, hf_frac -0.438, jolt_peak +0.291, jolt_rms +0.435, ln_v -0.257, bias -3.296.
