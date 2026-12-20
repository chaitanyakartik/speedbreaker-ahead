# Logistic-regression side model vs the breaker rule, leave one drive out (2026-12-20)

Protocol fixed before fitting: `PROTOCOL.md`. Re-run:
`uv run python results/ml-2026-12-20/fit_ml.py --store <repo>/.sba-data/raw-store [--write-model]`
(writes `results.json`, `tables.md`; `--write-model` writes `sba/params/ml_model.json`). The script imports
`results/calibration-2026-12-19/calibrate.py` for loading, tap matching and scoring, and first checks that the rule's
LODO comes out at the calibration's MAIN 9/2/1 over 6.54 km (it does).

## In plain words
1. The model is a logistic regression on five numbers the detector already computes for every bump: hit length,
   share of high-frequency energy, peak jolt, RMS jolt and ln(speed). It is plain numpy to fit and plain math to run,
   so the Lambda bundle stays the same size.
2. Honest test, same as the rule's: fit on 3 drives (the L2 strength and the alert threshold both chosen inside those
   3 drives), score the 4th, rotate. On main roads (>= 20 km/h) the model found **3 of 10** breakers and raised no
   false alarm (precision 3/3, recall 0.30, F1 0.46, 0 false alarms per km). The rule, scored by the same code, found
   **9 of 10** with 2 false alarms (9/11 real, F1 0.86, 0.31 per km).
3. So the model is clearly **worse than the rule** on this data. It is too cautious when it is trained without a
   drive: the 17:03 fold (6 of the 10 main-road breakers) caught only 1, because the other three drives hold just 4
   main-road breakers to learn from.
4. Fitted on all 4 drives (what ships), it scores MAIN 9/1/1 (F1 0.90), but that is IN-SAMPLE and says nothing about
   new drives.
5. Therefore the map keeps the rule as the gate. The model only adds `ml_p` (its probability) to every detection, as
   a second opinion to show and to improve as labelled drives come in.

## Pooled leave-one-drive-out

| arm, band | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| rule, MAIN | 9 | 2 (1 on pothole tap) | 1 | 0.82 | 0.90 | 0.86 |
| ML model, MAIN | 3 | 0 | 7 | 1.00 | 0.30 | 0.46 |
| rule, ALL | 12 | 9 (4 on pothole tap) | 6 | 0.57 | 0.67 | 0.62 |
| ML model, ALL | 5 | 2 (2 on pothole tap) | 13 | 0.71 | 0.28 | 0.40 |

False alarms per MAIN km (6.54 km): rule 0.31, ML model 0.00.

Per fold (model L2 / threshold, test MAIN TP/FP/FN; rule fold beside it): bus 1.0 / 0.10, 2/0/1 (rule 3/0/0);
16:43 0.3 / 0.20, 0/0/0 (rule 0/0/0); 17:03 1.0 / 0.15, 1/0/5 (rule 6/2/0); 17:31 0.03 / 0.30, 0/0/1 (rule 0/0/1).

Final (all 4 drives): L2 0.1 (inner LODO MAIN F1 by L2: 0.01 0.67, 0.03 0.95, 0.1 0.95, 0.3 0.80, 1.0 0.46; tie
0.03/0.1 -> larger), threshold 0.20. Standardised weights: hit_len +0.42, hf_frac -0.44, jolt_peak +0.29,
jolt_rms +0.44, ln_v -0.26, bias -3.30. Full tables: `tables.md`.

## Addendum: gradient-boosted trees (offline only)

Protocol addendum fixed and committed before fitting (`PROTOCOL.md`). Re-run:
`uv run --with scikit-learn python results/ml-2026-12-20/fit_gbt.py [--store ...] [--write-model]` (writes
`gbt_results.json`; `--write-model` adds `evaluation.gbt` to `sba/params/ml_model.json`, the LR model is untouched).
sklearn `GradientBoostingClassifier`, same features, labels, folds and scoring; grid (trees 50/100, depth 1/2, lr 0.1)
and threshold chosen inside the training drives. **Evaluated offline, not used in the pipeline** (no `gbt_p` on
detections, sklearn is not a runtime dependency).

| arm, band | TP | FP | FN | precision | recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| GBT, MAIN | 7 | 2 (1 on pothole tap) | 3 | 0.78 | 0.70 | 0.74 |
| GBT, ALL | 9 | 9 (3 on pothole tap) | 9 | 0.50 | 0.50 | 0.50 |

False alarms per MAIN km: GBT 0.31 (rule 0.31, LR 0.00). So the GBT finds more than the LR (7 vs 3 of 10) but still
fewer than the rule (9 of 10) at the same false-alarm rate: it does not beat the rule. Every fold picked the simplest
setting (depth 1, 50 trees); thresholds swung from 0.10 to 0.60. Per fold MAIN TP/FP/FN: bus 2/0/1, 16:43 0/0/0,
17:03 5/2/1, 17:31 0/0/1. Same tiny-n caveats as below apply (one breaker = 10 points of recall); this is one more arm
tried on the same 10 MAIN breakers, so a small edge over the LR is weak evidence.

## Caveats
- Tiny n: 198 candidate detections, 14 labelled breaker (of the 18 breaker taps, 3 have no detection in their window at
  all and 1 had its nearby detection taken by another tap in the one-to-one matching), 10 MAIN breaker taps. One breaker moves recall by 10 points.
- The 16:43 drive has no main-road time; in MAIN it can only add false alarms (it added none for either arm).
- L2 and threshold choices swing a lot between folds (L2 from 0.03 to 1.0); with 2-3 training drives the inner
  folds have 0-6 MAIN breakers each, so the selection is noisy. A likely (untested) reason for the low LODO recall.
- Labels are used as recorded, as in the calibration (no relabelling).
- The in-sample all-4 numbers are not a test result and are not quoted as one.
