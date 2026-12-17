# Prior art comparison: Intents Go vs Speed-Breaker Ahead

Intents Go (Intents Mobi, India, ~2020) is the closest shipped product. As of Dec 17, its Google Play listing shows the
last update in Aug 2024 and 10K+ installs (re-read at the listing before quoting). Most of the technical detail,
including the "more than three reports" rule, comes from a 2018 write-up of its predecessor app:
https://electronicsforu.com/resources/cool-stuff-misc/automated-navigation-technology-intent . The "removed after 10-19
clean passes" figure comes from 2020 press coverage, which gives 10 and 19 in different outlets:
https://mobygeek.com/features/this-pothole-mapping-app-will-alert-you-of-danger-15449 .

Other prior art to cite in the README:
- **Pothole Patrol** (MIT, 2008)
- **Nericell** (Microsoft Research India, Bangalore, 2008)
- **Speed-Breaker Early Warning System** (Jain et al., JIIT and IIIT-Delhi, 2012). It names fog and night.
- **Ather Pothole+ alerts** (scooters only, July 2026)
- **Waze** speed-bump alerts (from map data, not sensing)

| Feature | Intents Go | Ours: base | **Ours: upgraded (building)** |
|---|---|---|---|
| Accelerometer + GPS | yes | yes | yes |
| Gyroscope | unclear | yes | yes (also rejects turns) |
| Camera | no | no | dashcam as the ground-truth labeller |
| Speed-aware detection | yes | yes | yes |
| Direction of travel | yes | yes | yes (Amazon Location geofences, if time) |
| Service lane vs main road | yes | snap-to-road | snap-to-road |
| Braking/acceleration filtering | yes | yes | yes |
| Works across phones/vehicles | yes | yes | yes + phone orientation correction |
| Crowd consensus | >3 reports | consensus | trust score (rises on jolts, falls on clean passes, fades over time) |
| Staleness | deleted after 10-19 clean passes | yes | built into the trust score |
| Offline | recording only | yes | warnings work in airplane mode |
| Voice alerts ahead | ~200 m | yes | English + Hindi, timed by speed |
| **Speed breaker vs pothole** | no (one label) | yes | yes |
| **Severity grading** | no (planned only) | yes | yes |
| **Safe speed per breaker** | no | no | yes (fitted from jolt vs speed, tape-measured check) |
| **Road-quality score per section** | no | yes | yes |
| **Smoother-route option** | no | yes | Fastest vs Smoother |
| **Fog/night mode** | no | voice only | warning screen: distance ring, advised speed, beeps |
| **Published accuracy** | no (usage claims only) | precision/recall | + accuracy-vs-passes curve |
| **Judge-checkable proof** | no | no | Judge Replay page (dashcam + sensors + map, found/missed/false alarm) |
| Open, documented method | closed app | yes | public repo, `make prove` |

**New over prior art** (lead with these): breaker vs pothole, severity + safe speed, trust score, road quality + smoother route,
fog/night mode, measured accuracy, and replay proof. Everything above those rows is standard, done properly.
