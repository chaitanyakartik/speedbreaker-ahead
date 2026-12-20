# Results index

Every measured result lives in a `results/` folder together with the script that produced it. Labels are a passenger's
taps ("breaker" / "pothole") during the drive. "Main roads" means a median GPS speed of 20 km/h or more over ±15 s. The
samples are small: read each folder's caveats before quoting a number.

| folder | question | method | headline | caveats |
|---|---|---|---|---|
| [calibration-2026-12-19](../results/calibration-2026-12-19/RESULTS.md) | Which breaker rule should the map use, and how well does it do on a drive it was not tuned on? | Protocol fixed first (`PROTOCOL.md`). Leave one drive out over 4 labelled drives: grid-search the rule on 3, score the 4th, rotate. `calibrate.py` | Main roads: **9 of 10** breakers found, **9 of 11** alerts real (F1 0.86), **0.31 false alarms/km** (2 in 6.54 km). Old rule on its 3 unseen drives: F1 0.57, 2.0 false alarms/km. Shipped rule: hit_len >= 0.8 m, hf < 0.25, jolt >= 2.5 | Only 10 main-road breakers. All speeds: 12 of 18 found (F1 0.62). Live phone detector (older thresholds): 5 false alarms on main roads, 0 of 1 on its one fresh drive |
| [drive-check-2026-12-19](../results/drive-check-2026-12-19/REPORT.md) | Does the old rule (hit_len >= 1.0, hf < 0.25) hold on a new car drive, offline and live? | `score.py` over 3 drives, taps matched one to one in [tap-4 s, tap+1.5 s] | Offline: 6/6 main-road breakers on the new car drive, 3/3 on the bus drive. Live: 1/6 on the car drive. Offline flagged 8 other spots on the car drive (1 likely a breaker the labeller missed) | 9 main-road breakers, 5.6 km; the false-flag rate rests on one drive. Led to the live fix and the calibration |
| [live-fix-2026-12-19](../results/live-fix-2026-12-19/RESULTS.md) | Why did the live detector miss breakers that the offline one caught? | Diagnosis (`DIAGNOSIS.md`, `diag.py`), then replay of every drive through the live code before and after the fix (`run_replay.sh`, `score_live.py`) | Cause: live hf_frac kept 20-30 Hz vibration. Fix: compute hf_frac the offline way when an event closes. Car drive main roads: 1/6 -> **6/6** breakers popped; its 3 new no-tap pops are spots the offline rule also flags | One breaker passes at hf 0.247 against a 0.25 cut (a coin flip). Replayed with a bus wheelbase, the bus drive gets 2 more false pops. Checks: `VERIFY.md` |
| [bus-class](../results/bus-class/wheelbase-from-signal.md) | Can a bus's wheelbase be measured from its own drive, and does the rule work for a bus? | Lag analysis and autocorrelation on the bus drive's IMU; re-run of the detector as `bus` (`label-match-bus.txt` vs `label-match-car.txt`) | Wheelbase **not measurable** from this drive (body bounce at ~1.2 Hz hides the second axle); default 5.5 m from published sources (`docs/evidence/bus-wheelbase-sources.md`). As bus, the offline rule flags the same breakers as car | One bus drive, phone on a seat, in-sample |
| [navigate](../results/navigate/) | What does Navigate look like? | Screenshots of the three app looks | Screens only, no accuracy claim | Road quality on these screens is SIMULATED |
| [user-admin-views](../results/user-admin-views/) | What do the user and admin views look like? | Screenshots | Screens only | - |
| [ml-2026-12-20](../results/ml-2026-12-20/RESULTS.md) | How well does the small logistic-regression bump score (`ml_p`) do on held-out drives? | See that folder | See that folder | The rule, not the model, gates the map |

`make prove` re-runs the accuracy proof on real labelled drives (the raw drives are not in the repo, so a fresh clone
prints "no labelled real test drives yet"; the saved outputs and scripts are in each folder above); `make prove-sim` is a SIMULATED plumbing
check and is never quoted as accuracy.
