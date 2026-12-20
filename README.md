# Speed-Breaker Ahead

**A phone in the car feels every speed breaker, many drives merge into one shared map, and the next driver hears a
warning before the breaker is visible, at night or in fog.**

*Youtube Demo* : https://youtu.be/CxXiw0iZyo8
## The problem
Indian roads have many speed breakers that are unpainted, unsigned and hard to see in the dark. Winter mornings are
dark and can bring pre-dawn fog, so a driver often sees a breaker only when the car hits it. Navigation apps such as
Waze warn about speed bumps from map data, not by sensing the road; phone-sensing systems exist in research and on
some scooters, and how this one differs is in [docs/PRIOR-ART-COMPARISON.md](docs/PRIOR-ART-COMPARISON.md) and
[docs/SPEC.md](docs/SPEC.md) §2.3.

## What it does
- **Warns ahead.** On a road where breakers are on the map, the phone speaks "speed breaker ahead" at 100, 150, 200 or 300 m,
  chosen by your speed so there is time to react and brake ([web/src/lib/timing.ts](web/src/lib/timing.ts)). It works
  offline once the map is loaded.
- **One shared map.** Every recorded drive is uploaded, run through the detector on AWS, and merged with the other
  drives. A breaker seen on more drives is marked *confirmed*; a breaker seen once is marked *possible*.
- **Navigate.** Pick a destination and the app compares routes by time, breakers on the way and road quality.
  Only the breakers are real; **road quality is simulated** for now and the app labels it that way.
- **Crash countdown.** A hard impact plus a tumble or a sudden stop starts a 30 s countdown with speech. If nobody taps
  "I'm OK", the phone sends the time and location to our backend. It does **not** send SMS or contact anyone, and the
  backend has no alert route yet, so the request may get a 404 ([web/src/lib/crashsession.ts](web/src/lib/crashsession.ts)).

## Try it
- Live app: **https://main.d1ffa2n9l81sv7.amplifyapp.com**. Demo login: `user123` / `user123`.
- **Judges, 60 seconds at a desk:** open the live app, tap **Continue as guest**, then
  1. **Desk demo**: tap *Hear it*. The real warning engine replays a SIMULATED drive and speaks each warning before the breaker.
  2. **Road map**: every speed breaker mapped from our real drives.
  3. **Navigate**: pick two places; it compares routes by the real speed breakers on them (road quality there is SIMULATED, and labelled so).
  4. **Metrics**: kilometres driven, pipeline runs, and the rule vs ML detectors on held-out drives.
- Live map and Warn need a phone in a holder and a drive at 20-40 km/h.
- Use Chrome on Android, allow **precise** location and motion sensors, put the phone in a holder, and drive at 20-40 km/h.
  "Live map" records a drive and shows breakers as you pass them. "Warn" speaks warnings for breakers already on the map.
  "Road map" shows the shared map.
- No car handy? Open "Road map" to see the breakers collected so far around our test roads in Bengaluru.

## Screenshots
| Home | Road map | Navigate |
|---|---|---|
| ![Home](results/user-admin-views/user-home-cockpit.png) | ![Road map](results/user-admin-views/user-roadmap-cockpit.png) | ![Navigate](results/navigate/navigate-cockpit.png) |

More: [results/user-admin-views/](results/user-admin-views/), [results/navigate/](results/navigate/).

## How it works
1. **Record.** The web app (a PWA) logs the phone's accelerometer, gyroscope and GPS in chunks ([web/src/lib/recorder.ts](web/src/lib/recorder.ts)).
2. **Upload.** Chunks go straight to S3. When the drive ends, a Step Functions pipeline starts ([web/src/lib/uploader.ts](web/src/lib/uploader.ts)).
3. **Detect.** The detector turns the motion into the car's up/down axis, filters it, finds jolts above an adaptive
   threshold, and calls a jolt a breaker when it is long, smooth and strong enough ([sba/core/detect/](sba/core/detect/)).
4. **Merge.** Detections from all drives are clustered by place and direction, and each breaker gets a trust state
   (candidate, possible, confirmed, fading) ([sba/core/trust/](sba/core/trust/), [sba/core/geo/](sba/core/geo/)).
5. **Publish.** A small map file ("pack") with the breakers is published for the phones ([sba/core/pack.py](sba/core/pack.py)).
6. **Warn.** The phone checks which breakers are ahead on its own path and speaks in time for its speed
   ([web/src/lib/warner.ts](web/src/lib/warner.ts)). A lighter copy of the detector also runs live on the phone
   ([web/src/lib/live.ts](web/src/lib/live.ts)).

Full walk-through with file paths: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## AWS
Serverless, all in ap-south-1 (Mumbai), defined in CDK under [infra/](infra/):
**Amplify Hosting** (the web app), **API Gateway** HTTP API, **Lambda** (API + 4 pipeline steps, Python 3.12 on arm64),
**Step Functions** (the per-drive pipeline), **S3** (raw drives, derived files, packs), **DynamoDB** (drives and
hazards), **Amazon Location Service** (map tiles and routes), **SSM Parameter Store** (login and signing secrets),
**CloudWatch Logs** and **AWS Budgets**. Diagram and details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Results (small test, read the limits)
We hand-labelled 4 drives (a passenger tapped at each breaker). We tuned the map rule on 3 drives and tested it on the
4th, rotating through all 4 ("leave one drive out"). Main roads only (20 km/h and up):

| what | result | source |
|---|---|---|
| Breakers found | **9 of 10** | [calibration RESULTS](results/calibration-2026-12-19/RESULTS.md) |
| Alerts that were real breakers | **9 of 11** | same |
| False alarms | **0.31 per km** (2 in 6.5 km) | same |
| Same 3 car drives, old rule vs tuned rule | old: 8 false alarms in 4.0 km (2.0 per km, F1 0.57); tuned: 2 (0.5 per km, F1 0.80) | same |

**Limits, plainly:**
- Only 10 main-road breakers were in the test. One breaker more or less moves the recall by 10 points.
- Slow, crowded streets (under 20 km/h) are harder: 12 of 18 breakers found over all speeds.
- The live detector on the phone is less tuned than the map rule. Replayed on the same drives it raised 5 false alarms
  against the map rule's 2, and on the one drive not used to build it, it caught 0 of 1
  ([calibration RESULTS](results/calibration-2026-12-19/RESULTS.md), [live-fix RESULTS](results/live-fix-2026-12-19/RESULTS.md)).
- **Potholes cannot be told apart from other bumps yet.** The shared map and the warnings carry breakers only. The Live
  map does mark sharp jolts as "pothole?", but that cut is a guess from one drive and has not been tested
  (`LIVE_POTHOLE_MIN_HF` in [web/src/lib/live.ts](web/src/lib/live.ts)).
- A small logistic-regression model also scores every bump. The calibrated rule, not the model, decides what goes on the
  map. Its held-out numbers: [results/ml-2026-12-20/RESULTS.md](results/ml-2026-12-20/RESULTS.md).

Every results folder, with method and caveats: [docs/RESULTS.md](docs/RESULTS.md).

## Run it locally
No AWS account needed. The same code runs behind local adapters.
```
make setup        # uv + Python 3.12, npm ci in web/
cp .env.example .env
make test         # unit + contract tests, no network, no AWS
make prove        # accuracy on real labelled drives; the raw drives are not in the repo, so a fresh clone prints
                  # "no labelled real test drives yet" (the saved results are in results/)
make preview      # the built app + local API
```
`make help` lists every target.

## Repo map
| path | what |
|---|---|
| `sba/core/` | detector, clustering, trust, severity, pack, "ahead" test, navigate scoring |
| `sba/pipeline/` | the per-drive pipeline steps (same code locally and on Lambda) |
| `sba/adapters/` | local and AWS (S3, DynamoDB, Step Functions, Location) adapters |
| `sba/api/` | the HTTP API (FastAPI locally, Lambda on AWS) |
| `sba/eval/` | labels, matching and metrics behind `make prove` |
| `web/` | the phone app (Preact PWA): recorder, live detector, warner, maps |
| `infra/` | AWS CDK stacks |
| `tools/` | import, tuning, sync and deploy scripts |
| `tests/` | Python unit and contract tests (web tests sit next to the code in `web/src`) |
| `results/` | every measured result, with the script that produced it |
| `docs/` | spec, plan, contracts, learnings, architecture |

## Built with Claude Code
This project was built with Claude Code (design docs, code, tests, reviews). What the owner decided, what Claude did,
and what was caught and fixed is in [CONTRIBUTIONS.md](CONTRIBUTIONS.md).

## Credits
Third-party code, fonts and data with their licences: [THIRD_PARTY.md](THIRD_PARTY.md). Map data © OpenStreetMap
contributors (ODbL). Prior art: [docs/PRIOR-ART-COMPARISON.md](docs/PRIOR-ART-COMPARISON.md).

## License

MIT, see [LICENSE](LICENSE).
