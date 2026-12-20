# ML model protocol (fixed 2026-12-20, before any fitting; not edited afterwards)

SPEC §8.7 "Small model [Tier 3; PLAN K13]: logistic regression on the features plus ln v", built early as a side
score. The map's breaker rule stays the gate; the model only adds `ml_p` to each detection.

- Data: the same 4 labelled drives, the same derived `detections.json` and the same taps as
  results/calibration-2026-12-19 (PROTOCOL.md there). 01MA7393 (video drive) is never read.
  Self-check before anything else: the rule's LODO through this script must reproduce MAIN 9/2/1 over 6.54 km.
- Candidates: every offline detection of a drive (all classes, all bands).
- Features (one function, `sba/core/detect/ml.py: feature_vector`, shared by the fit and by run.py):
  `hit_len_m`, `hf_frac`, `jolt_peak`, `jolt_rms`, `ln_v` = ln(max(speed_mps, slow_kmh/3.6)) with slow_kmh = 8.
  Standardised with the training fold's mean and population sd. If any input is null, `ml_p` = null and the
  detection is not a positive (as the rule treats a null hit_len/hf).
- Training label: tap matching (calibrate.py convention) run once per drive over ALL candidates with non-null
  features: breaker and pothole taps in time order each take the unused candidate in [tap-4 s, tap+1.5 s] nearest
  tap-1 s. Label 1 = candidate matched to a breaker tap, else 0. Training uses candidates from all bands.
- Model: L2-regularised logistic regression, loss = mean log-loss + (lambda/2)·|w|² (bias not penalised), plain
  numpy Newton/IRLS from zeros, 100 iterations or step < 1e-10. No class weights. Deterministic.
- lambda grid: {0.01, 0.03, 0.1, 0.3, 1.0} (no unregularised point). Threshold grid: 0.05, 0.10, ..., 0.95.
- Threshold choice (inside the training drives only): the grid threshold maximising pooled MAIN F1 on the training
  drives (positives = p >= thr, scored by calibrate.py `score`). Ties -> the higher threshold.
- lambda choice (inside the training drives only): inner leave-one-drive-out over the training drives; for each
  lambda and inner fold, fit + pick the threshold on the inner-train drives, score the inner-held-out drive; pick the
  lambda with the best pooled inner MAIN F1. Ties -> the larger lambda.
- Evaluation: outer leave-one-drive-out over the 4 drives, exactly like the calibration. Each test drive is scored
  with the model (lambda, threshold, standardisation, weights) fitted on the other 3 through calibrate.py `score`
  (positives = p >= thr). Pooled MAIN and ALL TP/FP/FN, precision, recall, F1, MAIN FP/km.
- Beside it, from the same code path: the rule's LODO (calibrate.py `fit` + `score_rule`).
- Final shipped model: lambda by LODO over all 4 drives (the inner procedure above), fit + threshold on all 4 drives
  -> sba/params/ml_model.json with both LODO blocks. Its in-sample numbers are reported as in-sample.
- Numbers are reported whatever they are, model worse than the rule included.

## Addendum: gradient-boosted trees (fixed 2026-12-20, before fitting the GBT; the LR protocol above is unchanged)

- Model: sklearn `GradientBoostingClassifier` (training time only, `uv run --with scikit-learn`; not a runtime
  dependency, no pipeline inference: evaluated offline only). `random_state=0`, other settings sklearn defaults.
- Same data, same candidates, same features (raw `feature_vector`, no standardisation needed), same labels
  (the same tap matching), same outer LODO folds, scored by the same calibrate.py `score`. Script: `fit_gbt.py`.
- Grid: n_estimators in {50, 100} x max_depth in {1, 2}, learning_rate 0.1. Threshold grid 0.05..0.95 as above.
- Threshold: chosen on the training drives only, same rule as the LR (pooled MAIN F1, ties -> higher threshold).
- Grid choice: inside the training drives only, the inner leave-one-drive-out used for the LR's lambda (fit + threshold
  on inner-train, score inner-held-out, best pooled inner MAIN F1). Ties -> the simpler setting (smaller max_depth,
  then fewer trees), the analogue of the LR's "larger lambda".
- Reported: pooled LODO MAIN and ALL TP/FP/FN, precision, recall, F1, MAIN FP/km, whatever they are. Added as a
  "gbt" entry in ml_model.json's evaluation block; the shipped LR model is not refitted or changed.
