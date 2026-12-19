# Speed-Breaker Ahead: product and feature spec

Status: v3, Dec 17, 23:00 IST. Restructured into **build tiers** after the design review (the change log is at the end
of `docs/REVIEW.md`). This is the single source of truth for **what** gets built and **how it is judged correct**. The
companion files are:
- `docs/STACK-LOCAL.md`: how it is built and run on a laptop, designed so every piece has an AWS twin.
- `docs/AWS-MIGRATION.md`: how each piece moves to AWS, and what the video must show of AWS.
- `docs/PLAN.md`: the hour-by-hour plan to Sunday 23:00 IST, with gates and kill checks.

This repo is public. The file holds no private paths and no personal data.

**In one paragraph.** Speed-Breaker Ahead is a phone web app for drivers on dark, unlit roads. A passenger records drives
with the phone in a rigid mount. Simple threshold rules find the speed breakers in the motion data. AWS merges the drives
into a map of breakers coloured by severity. On the next drive the phone speaks a warning before each mapped breaker
("Speed breaker in 100 metres. Slow to 15."), and needs no network once the drive has started. Accuracy is measured on
one labelled route and printed by one command, `make prove`.

---

## Build tiers (read this first)
The hackathon expects a working prototype, not a full product. So the work is built in tiers:
- **Tier 1b starts only once the Tier 1 flow runs end to end on the laptop** (Gate 1 is the formal check on real data).
  The AWS part of Tier 1 continues alongside Tier 1b, and must be live by Gate 2.
- **Tier 2 starts only after Gate 2 passes.**
- **Tier 3 is not built this week.**

The detailed sections further down stay written in full, but each one carries a tag such as **[Tier 2; Tier 1 uses
§11.7]**, so nobody builds a Tier 2 version early.

**Two words to keep apart.** A **build tier** (Tier 1, 1b, 2, 3) says *when* a feature is built. A **detector level**
(level 0, 1, 2 in §8.7) says how much of the phone's motion data a detection uses. Tier 1 builds a level 0/1 detector.

| tier | what it is | gate (PLAN.md §5) | deadline |
|---|---|---|---|
| **Tier 1** | the working prototype | **Gate 1**: the local demo path 3× in a row. **Gate 2**: the same path on AWS | local by Fri 22:00; on AWS by Sat 15:00 |
| **Tier 1b** | the visual show | Gate 2 (together with Tier 1 on AWS) | app features (F12, F6b, F7b, F8) by Sat 15:00 (F12 by the 04:30 shoot set-up); F23: architecture diagram by 15:00, screenshots by Sat 19:30; F24: take 1 by Sat 23:00, final cut Sun 18:00 |
| **Tier 2** | if time | starts after Gate 2 passes; stops at the freeze | Sat 18:00 |
| **Tier 3** | after the hackathon | not built this week | — |

Tier 2 may start at Gate 2 while F23/F24 production continues; F23/F24 never wait on Tier 2.

**Departure from the Tier 1 date the owner gave ("by Fri night"):** the local Tier 1 chain meets it at Gate 1 (Fri
22:00), with first AWS contact at Sat 00:30. The AWS half lands Sat 08:00-15:00 because Friday's daylight goes to drives
and labelling (C21). Needs the owner's OK.

### Tier 1: the working prototype
The chain: record a drive → find the speed breakers → show them on a map coloured by severity → speak a warning before
each one → run the processing on AWS → prove the accuracy with one number.

| id | feature | acceptance (one line) | details |
|---|---|---|---|
| F1 | **Record a drive**: the phone web app (one Start tap; rate and GPS chips; sync taps; passenger pad [Breaker] [1] [2] [3]; IndexedDB; Export drive). The Sensor Logger app is the backup recorder | a 10-min lap is exported, imported with `make import-drive` and run through `make process`, with no gap > 500 ms and the measured motion rate logged | §5.1, §6.3, §8.1 |
| F2 | **Find speed breakers** with simple threshold rules: detector level 0/1, phone in a fixed rigid mount, one gravity direction per drive | on the test laps, `make prove` prints per-pass breaker precision and recall | §8 |
| F4 | **Merge drives**: detections within 15 m with the same heading become one hazard per direction. Each crossing is a hit, clean or neutral pass. Trust is a pass count with time decay | the same drives processed in two orders give identical hazards after `make rebuild`; re-uploading a drive changes nothing | §9.4, §10.1, §10.8 |
| F5 | **Severity and advised speed from a table**: the jolt is scaled to 20 km/h, then graded 1-3, then mapped to 25 / 15 / 10 km/h | every confirmed breaker has a grade and an advised speed, or "slow down" with a reason | §11.7 |
| F21 | **Map coloured by severity**: MapLibre with OpenStreetMap tiles. One pin per hazard, coloured by grade, dashed while unconfirmed, with a direction arrow; a tap opens a small popup | every hazard in the current pack is on the map, and the OSM attribution is visible | §6.6 |
| F6 | **Voice warning ahead**: the "ahead" test (§7.3); the speed-chosen first call (§7.2, Day/Night reaction time); the 50 m reminder; English clips pre-rendered with Amazon Polly; a plain screen with the advised speed, the distance and "SPEED BREAKER" | replaying a recorded lap fires the first call at the §7.2 band for every confirmed hazard ahead, and the opposite direction stays silent | §7.2-§7.4, §7.6 |
| F7 | **No network needed while driving**: the pack and the clips are loaded into memory at Start | with the network turned off after Start, every warning on a lap still plays | §7, STACK-LOCAL §3.1 |
| F9 | **Desk demo**: the same warning engine on a recorded lap at 1×, 2× or 4×, labelled REPLAY | a laptop visitor hears a warning within 2 clicks | §5.6 |
| F10 | **Safety rules** (§3) | controls lock above 10 km/h; the advisory line is on the safety card; consent is recorded for everyone on camera | §3 |
| F2b | **One-number proof**: one labelled route. `make prove` prints per-pass breaker precision and recall, with n and Wilson 95% intervals, on test laps never used for tuning | runs offline from committed data in < 60 s; a git pre-push hook fails if the numbers move | §13 |
| F22 | **On AWS**: API Gateway issues upload URLs; chunks go to S3; Step Functions runs Detect → Merge → Publish (Lambdas); hazards and passes go to DynamoDB; the pack and the Polly clips are served from CloudFront | a phone upload over the CloudFront URL ends in a green execution and a new pack (or through `make push-drives` under AWS-MIGRATION §8 item 1); `make parity` shows AWS equals the local run | AWS-MIGRATION §7 |

**Optional in Tier 1:** the Amazon Location base map in place of the OSM tiles. It is a style URL and an API key (about
30 min), done only if the key works and the rest of Tier 1 is finished.

**Tier 1 is never cut.** Each piece has a named fallback instead:
- capture → Sensor Logger;
- Polly blocked → the macOS `say` pack, labelled "local voice";
- an AWS piece not live by Gate 2 → its shot is labelled LOCAL (same code);
- the OSM tile policy rules out the deploy → the PMTiles extract (`tools/pmtiles_extract.sh`), about 1 agent-hour, paid
  from slack.

### Tier 1b: the visual show
| id | feature | acceptance (one line) | details |
|---|---|---|---|
| F12 | **Fog/night warning screen**: a shrinking amber ring; a big advised speed (red above it, green at or below); beeps; Night mode (on automatically from sunset) and Fog mode (+1 s reaction time) | replaying at 40 km/h past a breaker advised at 15 or 25 km/h, with t_clip read from the manifest, fires the first call at 150 m in Fog and 100 m in Night (a grade-3 breaker, advised 10, gets 150 m in both); beeps play only above the advised speed + 3 km/h | §7.1, §7.2 |
| F6b | **Two exception states**: GPS weak and no data | both trigger in the desk demo, on a lap with a GPS gap and an undriven stretch | §7.5 |
| F7b | **Offline app**: a service worker caches the app, the pack and the clips | in airplane mode, a reload then Start plays a clip within 2 s (test T6) | STACK-LOCAL §6.1 |
| F8 | **Simple Replay**: the dashcam video beside the sensor trace and the map, on one playhead; a sync nudge; detections drawn on the trace; the drive's `make prove` numbers in the header | loads signed out from CloudFront; its numbers equal `make prove DRIVE=<id>` | §15 |
| F23 | **README visuals**: 5+ real screenshots and an architecture diagram | every image loads on GitHub, signed out | STACK-LOCAL §1 |
| F24 | **The video** (§16) | under 3:00; opens signed out on a phone; every shot shows a Tier 1 or 1b feature (Tier 2 only if built) | §16 |

**If Saturday 15:00 is at risk,** Tier 1b is trimmed in this order (first cut first):
1. the no-data state;
2. the GPS-weak state;
3. the service-worker reload (F7 still covers driving offline);
4. the Replay's map pane (the video and trace stay).

**Never cut from Tier 1b:** the ring and digits, Fog timing, the Replay's video and trace, the README visuals and the
video.

### Tier 2: if time
Tier 2 starts only after Gate 2 passes and stops at the Saturday 18:00 freeze. It is built top to bottom, so it is cut
bottom-up. Each item replaces or extends a Tier 1 piece and never blocks it. Any item that changes the pack or the
numbers is followed by the re-freeze chain in PLAN.md §5.

| order | id | feature | replaces or extends | acceptance (one line) | details |
|---|---|---|---|---|---|
| 1 | F5b | Per-breaker advised speed from jolt-vs-speed fitting (pooled slope, guard, band-table fallback, interval) | the §11.7 table | every confirmed breaker has `method` ∈ {pooled, band_table, none}; the scatter is shown | §11.1-§11.4 |
| 2 | F4b | Trust as tempered log-odds (re-fire rate, clamp, half-life decay) | the §10.8 count | the §10.2 worked sequence reproduces exactly | §10.2-§10.7 |
| 3 | F8b | Live precision and recall on the Replay: counters, found / missed / false-alarm markers, next miss and next false alarm | the static header numbers | the final counts equal `make prove DRIVE=<id>` | §15 |
| 4 | F16 | Accuracy vs passes curve (with after-merge precision and recall), as a Replay tab | — | the tab's curve equals the `pr_vs_passes.png` data | §13.4 |
| 5 | F18 | Fastest vs Smoother route toggle (gated) | — | built only if the route gate passes | §5.3, §12.3 |
| 6 | F11 | Hindi clips, with a native speaker's proof-listen | English only | every Hindi clip in the sign-off subset is signed off | §7.6 |
| 7 | F3 | Potholes as a second class (detector level 2) | breaker and bump only | a confusion matrix is printed; pothole numbers reported, no target | §8.7 |
| 8 | F17 | A road-quality score per 50 m segment, coloured on the map | — | relative colours; the legend says "relative" | §12.1-§12.2 |
| 9 | F25 | Phone orientation correction (tracked gravity, remount detection, forward axis) | one gravity direction per drive (rigid mount) | a seat-mounted lap finds the same breakers as a rigid one, give or take 1 | §8.4 |
| 10 | F26 | SnapToRoads with the OSM corridor (nearest edge, 50 m bins, chainage) | raw GPS + heading | `make parity` within 5 m; location error reported raw vs snapped | §9.2 |
| 11 | F20 | CRAWDAD Delhi recall check | — | reported as "different city, 2012 phones, no retuning" | §13.7 |

**Parked after item 11** (not on the owner's list; only if everything above is done):
- F15, the full Hazard detail page (Tier 1 has the pin popup);
- F13, the tape-measure check;
- the Polly voice state machine (Tier 1 renders the clips from the laptop).

### Tier 3: after the hackathon
- Amazon Location geofences for "what's ahead" (F19, `/v1/ahead`).
- An offline base map. Tier 1 caches only the hazard list; the warning screen needs no map.
- Camera-based detection.
- Google Maps integration.
- CarPlay and Android Auto.
- A Kannada voice (Polly has none).
- Also parked here: the two-device run (F14), the small learned model (§8.7), native apps, accounts and login,
  real-time push.

**Never, in any tier:**
- any LLM or Bedrock feature (rule 5 below);
- haptics;
- microphone detection;
- automatic fog detection (Fog is a manual toggle).

**The one cut order:**
- Tier 3 never starts.
- Tier 2 is cut bottom-up (F20 first, F5b last).
- Tier 1b is trimmed as listed above.
- Tier 1 is never cut; it uses its fallbacks.

The AWS-side order is in AWS-MIGRATION.md §8.

---

**How to read the tags.** Every number carries one:
- **VERIFIED:** checked against a public source, linked in §19.
- **DEFAULT:** a starting value. It is tuned on the dev drive (D1), then frozen before any reported number.
- **HYPOTHESIS:** a guess that a drive will confirm or kill. Each one names its check.
- **DAY-1 MEASURE:** an unknown that is measured on the device before anything relies on it. No value is asserted.
- **UNVERIFIED:** a fact that must be re-read at the source before it goes on screen or into the README.
- Values in `{braces}` are measured later and are **never typed in by hand**. They are read from the results files.

**Five rules that run through the whole spec:**
1. **Speed breakers are the headline.** Potholes are a second class only if Tier 2 reaches F3. Road quality is map
   colouring only (Tier 2, F17).
2. **Every feature is tied to a beat in the demo video** (§16), and the video shows only Tier 1 and 1b features, plus a
   Tier 2 feature only if it was built. The hackathon gives no credit for anything the video does not show. **The
   writeup claims only what the video shows;** anything else built sits under "Built, not in the video" in the README.
3. **A visitor at a desk has no motion sensor and is not in Bengaluru.** The app's first screen on a laptop is a real
   recorded drive played through the real warning engine (§5.6, §15).
4. **Nothing simulated goes unlabelled.** Replays carry a REPLAY label, any time-decay demo carries SIMULATED, and any
   seeded hazard says so.
5. **No LLM.** The detector, the trust score and the advised speed are plain code anyone can inspect. "The model
   proposes, code decides" holds because there is no model to overrule.

---

## Glossary (terms used throughout)
| term | meaning, with an example |
|---|---|
| **Speed breaker** | A raised strip across the lane (also called a speed hump or speed bump). Many in India are unpainted and unsigned. |
| **Pothole** | A hole in the road surface that a wheel drops into. |
| **Hazard** | One breaker or pothole on the map, **for one direction of travel**. A breaker across both sides of an undivided road is two hazards. |
| **Drive** | One recording, from Start to Stop. Each lap of a test loop is its own drive. ID: a ULID made on the phone. |
| **Pass** | One crossing of a known hazard's spot by a drive, in the hazard's direction. Outcome: **hit** (the detector fired), **clean** (it didn't, and the pass was fast enough to count), or **neutral** (too slow or poor GPS: no evidence either way). |
| **Jolt** | The peak vertical shake at a crossing, in m/s², after gravity and slow body motion are filtered out. 1 g is 9.81 m/s². |
| **IMU** | The phone's motion sensors: the accelerometer (shake) and the gyroscope (rotation). |
| **Trust** | How sure the map is that a hazard really exists. Tier 1: a pass-count score s with time decay (§10.8). Tier 2: a probability P(real), 0 to 1, stored as log-odds L, where P = 1/(1+e^−L); L = 0 means P = 0.5. |
| **Advised speed** | The speed the app tells you to slow to. Tier 1 reads it from the breaker's severity grade (§11.7); Tier 2 fits it per breaker from past passes (§11.2). It is advice, not a safety limit. The UI never says "safe speed". |
| **Comfort line (J\*)** | The jolt level the driver rates "1, fine" on a 1-3 scale. A chosen convention. |
| **Severity grade** | 1 (mild), 2, or 3 (severe). Tier 1 grades the breaker's jolt scaled to 20 km/h (§11.7); Tier 2 derives it from the fitted advised speed. |
| **Precision / recall** | Precision: of the hazards the app reported, the share that were real. Recall: of the real hazards crossed, the share the app found. |
| **Ground truth / labels** | The answer key: breakers marked by hand from the dashcam video, by timestamp. |
| **Dev drive / test drive** | Dev drives tune the thresholds. Test drives are scored with frozen thresholds and give every reported number. |
| **Hazard pack** | A small JSON file of hazards, trust and advised speeds that the phone caches, so warnings work offline. |
| **Clip pack** | The pre-rendered voice clips the phone caches: rendered with Amazon Polly (macOS `say` only as a labelled fallback). |
| **Chainage** | Distance in metres along a road from the start of that road segment. Two points on one road compare by chainage. |
| **Corridor** | [Tier 2] The demo roads: OpenStreetMap ways around the test loop, split into 50 m bins per direction. Tier 1 uses raw GPS and heading instead. |
| **Build tier** | When a feature is built: Tier 1 (prototype), 1b (visual show), 2 (if time), 3 (after the hackathon). See "Build tiers" at the top. |
| **Detector level** | How much of the motion data a detection uses: level 0 (magnitude only), 1 (gravity-aligned), 2 (vehicle frame) (§8.7). Not the same as a build tier. |
| **Geohash-6 / -7** | Short text codes for map squares, about 1.2 × 0.6 km and 153 × 153 m. Used only as lookup keys, never as identity. |
| **ULID** | A sortable unique ID made from the time plus random bits. It can be created offline. |

---

## 1. Decisions, and the conflicts they settled

**Since the tiering (v3)** these decisions describe the full design. Where Tier 1 uses a simpler rule, it is named here and
not repeated in each row: C1 trust maths → Tier 1 uses the count score (§10.8); C5's product rule and C6's speed fit →
Tier 2 (Tier 1 uses the table, §11.7); C9 → Tier 1 renders the 53 English clips without potholes; C14 → Tier 1 uses raw
GPS and heading, no corridor; C15 → Tier 1b uses a list of driven points for "no data" (§14.7).

Three design drafts were merged into this spec. Where they disagreed, the tie-break was:
- the detection and data draft owns the maths and the evaluation;
- the product draft owns the screens, voice, timing and video;
- the architecture draft owns storage, the API and infrastructure;
- a verified external limit beats all three.

| # | topic | option A | option B | **decision** | why |
|---|---|---|---|---|---|
| C1 | Trust maths | Sequential log-odds, re-fire rate f = 0.15, start P = 0.60, clamp, half-life decay to a floor (120 d breakers / 21 d potholes) | Log-odds sum with per-pass exponential decay, f = 0.05, start P = 0.10, τ = 30 d / 7 d | **A's maths, computed by B's method**: trust is never accumulated; it is re-derived by folding every stored pass in time order (§10) | A's re-fire rate is what stops a manhole reaching 0.99; the clamp makes a repaired breaker fade after 3 clean passes. B's "derive from pass records" makes retries and re-uploads harmless. |
| C2 | Pass key | `(hazard, drive)` | `(hazard, drive, crossing_seq)` | **B** | Several crossings in one recording must survive for the speed fit. |
| C3 | Who counts as one contributor in the demo | per device per day | per drive | **per drive in evaluation and demo; per device per day in the product** (config switch) | Two days and two phones would otherwise freeze every hazard after its first pass. The curve is labelled optimistic. |
| C4 | Laps | 2 laps per direction in one recording | — | **Each lap is its own drive** (stop and start between laps) | With one recording, the second lap gets half weight and a breaker stalls at P = 0.78, below "speak". |
| C5 | Clean-pass gate | ≥ 12 km/h, GPS ≤ 15 m, lateral ≤ 12 m | ≥ 10 km/h, ≤ 20 m, ≤ 10 m | **A, plus one product rule**: once a breaker has a fit, a pass counts as clean only if the fit predicts a jolt the detector would see | A slow pass after a warning must never lower trust. |
| C6 | Speed fit inputs | every qualifying pass, hit or not | hits only | **A** | Hits only drops the gentle slow passes, which are exactly the ones that set the advised speed (censoring). |
| C7 | Reference speed and severity | 20 km/h; grade from advised speed | 25 km/h; grade from jolt bins | **20 km/h; grade from advised speed** | One source of truth for the grade. |
| C8 | Warning distances | Speed-chosen first call at 100/150/200/300 m, reminder at 50 m | Fixed 150 / 100 / 50 m | **Speed-chosen** (§7.2) | A fixed 150 m call comes 27 s early at 20 km/h and too late above 50 km/h. |
| C9 | Clip set | 116 clips | ~54 clips | **126 clips**: the 116, plus 10 for "bump ahead" (`bump_unknown`), which had no clip | Every warning the engine can emit must have a clip. |
| C10 | Per-pass match window | ±1.0 s, one-to-one | ±2 s or ±20 m | **±1.0 s one-to-one** for the headline; ±2.0 s reported beside it as a sensitivity check. After merge: 20 m. | 1 s is about 8 m at 30 km/h, inside GPS error. The Replay shows exactly the rule the proof uses. |
| C11 | Proof command | `python replay.py --drive d03` | `make prove` | **`make prove`** (`make prove DRIVE=<id>` for one drive) | One name everywhere. |
| C12 | Detector front end | 0.3 Hz Butterworth gravity, 0.5-20 Hz band-pass, MAD background | 1 s moving-average gravity, 60 s std | **A** | A argues its cut-offs against breaker crossing times (§8.4). |
| C13 | Lambda dependencies | container image (numpy, scipy, shapely, pandas) | numpy-only zip | **numpy + scipy in one zip, no Docker**; no shapely (the nearest-edge step is plain numpy); pandas, pyarrow and matplotlib only in the laptop eval tools | scipy is needed for the filters. The corridor is a few hundred edges, so brute force is fine. |
| C14 | Road table and snapping | Own OSM corridor, 50 m bins, heading-aware nearest edge | passthrough locally | **A on both backends**; on AWS, SnapToRoads runs first, then the same nearest-edge step | SnapToRoads returns no segment ID (VERIFIED), and merging, passes and coverage all need one. |
| C15 | Coverage unit | 50 m directed bins | geohash-7 × 8 directions | **50 m directed bins** for road colour, "no data" and clean passes | One unit, so the three can't disagree. |
| C16 | Chunks | 30 s, POST through the API | 60 s, presigned PUT straight to storage | **60 s, presigned PUT**; flushed to on-phone storage every 5 s | Keeps bulk data out of Lambda and the API. |
| C17 | Privacy trim | 200 m, all data | 300 m, fixtures only | **300 m, GPS only, on the phone before upload**; IMU samples are kept | The sync taps happen at the start, so the IMU near the start must stay. IMU alone reveals no place. Laps that start on the route can switch the trim off. |
| C18 | Config format | YAML | JSON | **JSON** (`sba/params/default.json`, `sba/params/frozen.json`, inside the package so the Lambda bundle carries them) | No YAML parser needed in Lambda. |
| C19 | Rate profile cut-offs | 50 Hz if ≥ 45 Hz, else 25 Hz | low-rate flag below 40 Hz | **≥ 45 Hz → 50 Hz profile; 25-45 Hz → 25 Hz profile (breakers only); < 25 Hz → recording blocked, use Sensor Logger** | Matches the pre-flight colours. |
| C20 | Advised speed of 5 km/h | say "slow to 10", show "crawl" | — | **Say "slow down" (no number), show "5 · crawl"** | Never speak a number higher than the advice. |
| C21 | Build order | AWS hosting first, Fri 08:30 | local first | **Local first, then AWS** (PLAN.md), with first AWS contact early: the account smoke on Thursday night and a first `cdk deploy` on Friday night (about Sat 00:30). mkcert/LAN plus Sensor Logger is the named fallback for an unstable origin. | The owner's stated order, and drive 1 must not depend on a same-morning first deploy. |

Smaller one-line picks: "drive", not "trip". The UI says "advised speed". Hazard IDs are `hz_<gh6>_<ulid>`. Sync is
two firm knuckle taps on the dashboard 1 s apart, at Start and again at Stop.

---

## 2. The product in one page

### 2.1 The one sentence
> **An airport-cab driver in Bengaluru, on a 4:30-6:30 am December pickup run through dark, unlit roads, hears "speed
> breaker in 100 metres, slow to 15" with no signal, and the 15 comes from how hard that exact breaker jolted earlier
> passes.**

(If Tier 2's F5b is built, the last clause becomes "was fitted from earlier passes over that exact breaker".)

**Persona:** "Manju", an airport-cab driver. Manju is a persona, and the writeup says so. If a real driver agrees to be
filmed (with consent on camera, §3), use their real first name and replace the persona everywhere.

**Second user, named but not filmed:** a driver on North Indian highways in fog season (December to February). Fog mode
(§7.2) is built for them.

### 2.2 Why this season (honest wording for Bengaluru)
Use these lines in this order. Never claim "X deaths from hitting a breaker in fog": no dataset links the two.
1. **Winter mornings are the darkest of the year.** From mid-December to late February, Bengaluru's sun rises after
   06:30 (latest about 06:46 in late January; UNVERIFIED, re-read at timeanddate.com), so a 4:30-6:30 am airport run is
   in the dark.
2. **Winter brings radiation fog to Bengaluru before dawn, roughly November to February.** On Dec 10, dense fog cut
   Kempegowda airport visibility to about 100 m and delayed dozens of flights between about 06:15 and 07:45. Reported
   counts conflict (36-78), so say "dozens" and cite the news source in §19 (re-read before use; off screen until
   re-read).
3. **The stakes are largest in North India.** MoRTH *Road Accidents in India 2024*: crashes in "foggy & misty" weather
   killed 15,115 people (8.5% of deaths) (UNVERIFIED until re-read on morth.gov.in). Caption: weather at the time of the
   crash, not its cause.
4. **December is a peak month.** December 2024 had 16,007 road deaths, the second-highest month (UNVERIFIED, same
   report).
5. **Speed breakers are often unpainted and unsigned** (news reports; qualitative). MoRTH has had no speed-breaker
   category since about 2016, so say "not counted", never a number.

### 2.3 Prior art, and what is different
**Never say** "first app to warn of speed breakers". Waze, Intents Go and Ather already warn.

| prior art | what it does | what we add |
|---|---|---|
| Pothole Patrol (MIT, MobiSys 2008) | Accelerometer + GPS on taxis; clusters by location and heading; potholes | Breakers as the headline, severity and advised speed, a driver-facing warning |
| Nericell (Microsoft Research India, SenSys 2008, Bengaluru) | Phone sensors detect bumps, braking and honking | Per-breaker advised speed, a trust score with decay, offline voice |
| Jain et al., *Speed-Breaker Early Warning System* (NSDR 2012, Delhi) | Names night and fog as the motivation; warns of known breakers | Fog mode as a behaviour (timing), a per-breaker advised speed, merged trust, published accuracy |
| Intents Go (India, about 2020) | Accelerometer + GPS; more than 3 reports marks a hazard; voice alerts; removed after 10-19 clean passes | Severity, advised speed, a trust score that fades after 3 clean passes, measured precision and recall (the pothole split is Tier 2) |
| Ather Pothole+ Alerts (2026, its scooters only) | Fleet-sensed hazard alerts during navigation | An open web app for any vehicle, an advised speed, an open method and accuracy |
| Waze | Speed-bump alerts from map editors and partners; user-reported potholes | Sensed, not edited: severity and advised speed per breaker |

**Pitch line:** "Phone-sensed bump maps have existed since 2008. What nobody publishes is *how slow* to take each breaker,
how sure the map is, and how accurate it is. We measure all three, and the warning works in airplane mode."

**New over prior art** (lead with these): severity plus advised speed per breaker, the trust score, fog/night timing,
measured accuracy, and a replay anyone can check. (The breaker vs pothole split joins the list only if Tier 2's F3 is
built.)

---

## 3. Safety, consent and privacy [Tier 1, F10: all of it]
1. **Set up while parked. Zero touch while moving.** Above 10 km/h (GPS speed) every control is disabled, and **the
   driver uses no gesture at all**. On `/drive`, two gestures remain for a **passenger only**: tap anywhere to mute for
   60 s, and a 2 s long-press in a corner to stop. On `/record` (passenger) the label pad and the Stop long-press stay
   active, and there is no tap-to-mute (it would swallow pad taps). The first-run card says: "Set this up before you
   drive. While moving, it only talks. A passenger handles recording and muting."
2. **Advisory only.** Setup and About carry the line: "Advice from past passes, not a safety limit. Obey road signs and
   conditions."
3. **Mounted phone.** The phone sits in a rigid dash or windscreen mount, screen on, charger in. Pre-flight checks that
   the phone is still for 3 s.
4. **Filming.**
   - A passenger films, or a dash-mounted second phone runs hands-free. The driver never touches a phone while moving.
   - Everyone who appears or is heard on camera says "I'm OK being in this video" on camera first. The clip is kept
     privately.
   - **Anyone whose drive, voice or dashcam footage is published** (repo, Replay, video) agrees on camera or in writing
     first; the record is kept privately. This covers a cab driver (R-B) and a friend's Sensor Logger and dashcam
     drives (R-D).
   - Breaker **crossings** for the speed fit are **capped at 30 km/h** (about the ~25 km/h hump design speed IRC:99
     implies, §11.3). The **first crossing of each breaker is at 15 km/h or less**. The rear seat stays empty on
     speed-sweep laps. The hook's lurch (§16, 0:00) is filmed at 25 km/h or less.
   - The owner never drives a recorded or filmed car drive; he runs every drive from the passenger seat or pillion
     (the one exception is the solo two-wheeler rung R-C', daytime only, after at least 6 h of sleep, §18.1).
5. **Privacy.**
   - The phone nulls GPS fixes within 300 m of the first and last fix of every drive before upload. IMU samples are kept
     (they reveal no place, and the sync taps live there). A "start is on the test route" switch turns this off for laps.
   - Uploads carry a random install ID and a random drive ID. No name, no phone number.
   - Committed data is cropped to the test-route polygon `data/route/route_polygon.geojson` (drawn by hand around the
     loop, Tier 1; the Tier 2 corridor replaces it). `freeze-fixture` crops to it and refuses to run if the file is
     missing, and a unit test asserts that no committed GPS fix lies outside it.
   - **The plate and face check and blur apply to every published frame:** the Replay export (640×360), the YouTube
     video and the README screenshots.
6. **Vehicle class is declared per drive:** car, auto, two-wheeler or bus. Fits and comfort lines are kept per class. Advice
   fitted on a two-wheeler is never shown to a car.

---

## 4. Features with acceptance criteria
Moved to **"Build tiers"** at the top of this file. The F-ids are unchanged (F1-F20), with new ids for the tier split:
F2b (the proof command), F4b, F5b, F6b, F7b, F8b, and F21-F26. Each feature's video beat is in §16.

---

## 5. User flows

### 5.1 Flow A: Record a drive (passenger)
1. **Home → Record.** Pick vehicle class and mount position. Toggle "start is on the test route" for laps.
2. **Pre-flight** (§6.2), one Start tap.
3. **Dashcam first.** The app asks "Dashcam rolling?" and waits for Yes. Then "Tap the dashboard twice, firmly". It
   shows "Tap twice now", stores a marker timestamp, and shows the max |a| over the last 2 s as a check ("peak
   14 m/s² ✓"). The double spike itself is found offline in Python (§13.3); the phone runs no detector. The same
   prompt repeats at Stop. Two marks let the Replay correct clock drift.
4. **Driving.** The Record screen (§6.3) shows the live rate, GPS accuracy, speed and heading (the pass counter for
   known breakers is Tier 2). The passenger can tap **[Breaker]** at a crossing (**[Pothole]** joins in Tier 2, F3) and
   **[1] [2] [3]** comfort after it, and says the rating aloud too, so the dashcam audio keeps it.
5. **Stop** (long-press). Second sync tap. A summary card shows distance, minutes, measured Hz, detections, labels and
   upload state.
6. **Upload** (the AWS part of Tier 1; until then, Export drive → AirDrop → `make import-drive`). At once if online,
   otherwise queued (shown in My drives). The server runs Detect → Merge (match, severity, trust) → Publish and the card
   turns "Processed: 7 breakers, 2 new".

**Fallback on any failure: Sensor Logger.** Record with the Sensor Logger app and import the zip. Same pipeline, tagged
`source: sensor_logger`. **Run it alongside the web app on drive 1 as insurance.**

**What the first drives must capture (can't be added later):** the sync taps; at least 3 passes at clearly different
speeds per demo breaker (about 15 / 25 / 30 km/h, within the §3.4 caps; Tier 1 needs only the hits, but Tier 2's fit
needs the speed spread and it can't be added later); both directions; one night run (D5, Saturday pre-dawn); spoken
comfort ratings.

### 5.2 Flow B: Drive with warnings (driver hears, passenger sets up) [Tier 1; modes and ring Tier 1b; Hindi Tier 2]
1. **Home → Drive.** Mode (Day / Night / Fog; Tier 1b). Night is on automatically from local sunset to sunrise, computed
   on the phone. Language: English in Tier 1; हिन्दी joins with F11 (Tier 2).
2. **Pre-flight** with the pack check: "Pack ready: {n} hazards · {k} clips · built {time}".
3. **Start warnings.** One tap grants motion permission, unlocks audio (synchronously, before any `await`), takes the
   wake lock and plays "Warnings on. Offline pack ready." If on-device test T11 shows one tap can't do all three, use
   two taps: "Allow sensors", then "Start sound".
4. **Cruise** (§7.1) → **Approach** (the ring is Tier 1b) → **At hazard** → **Passed** for 2 s ("Passed · scored after upload"; the phone runs
   no detector, so hit or clean is decided by the pipeline). The warning session also records, so every warned pass feeds trust.
5. The exception states (§7.5) can take over at any time.

### 5.3 Flow C: Fastest vs Smoother [Tier 2, F18, gated]
Two route cards side by side, each with minutes, km, breakers (severe count), potholes and data coverage %. The app
never picks. It shows the trade: "+3 min, 6 fewer breakers". Coverage below 60% on either route shows "Not enough data to
compare: we've driven {c}% of this route" (a failure beat). Built only if the gate in §12.3 passes.

### 5.4 Flow D: Judge Replay (desk) [Tier 1b, F8; next miss / false alarm Tier 2, F8b]
Laptop Home shows "On a laptop? Watch a real drive →", or go straight to `/replay`. The default drive is the best
labelled **test** drive. Next miss / Next false alarm buttons jump to failures. Full spec in §15.

### 5.5 Flow E: Hazard detail [Tier 2, F15; Tier 1 has a pin popup]
**Tier 1 popup:** type, direction, grade, advised speed (or "slow down"), trust state, hits and cleans, last seen.

**Tier 2 page:** Map → tap a pin → type, direction, trust state and history, severity, advised speed with its scatter and fit, tape
measurements, passes, devices, last seen, and "Replay this pass". The **"What if nobody drives here for N days?"** slider
is labelled **SIMULATED**.

### 5.6 Flow F: Desk demo of the warning screen [Tier 1, F9]
"Try the warning screen on a recorded drive" runs **the same warning engine** on a recorded GPS trace at 1×, 2× or 4×.
The REPLAY label stays on screen with the drive's date, place and vehicle. It is also the fallback for the night shot.

---

## 6. Screens
Visual base: dark UI, amber `#FFB000` accent, red `#FF3B30` = over the advised speed, green `#34C759` = at or below it.
Numbers use a tabular font (Inter with tabular figures, SIL OFL 1.1; credited in `THIRD_PARTY.md`). Large digits take at least 30% of the viewport height. Laptop layouts come first; the phone
must still work.

### 6.1 Home `/` [Tier 1]
- Product line: "Know every speed breaker before you see it."
- Four tiles: **Drive with warnings**, **Record a drive**, **Map**, **Watch a real drive (Replay)**. Pack status chip,
  My drives, About.
- **Laptop** (fine pointer, no touch; not "no motion events", since iOS sends none before permission): Replay and the
  desk demo move to the top; Drive and Record say "Best on a phone".
- First visit: the safety card must be dismissed once. Pack missing: "Download hazard pack (needs signal once)".

### 6.2 Pre-flight `/check` (shared by Drive and Record) [Tier 1; the "Offline ready" row Tier 1b]
One Start tap runs the permission rows in order inside one user gesture.

| row | pass | fail state and fix |
|---|---|---|
| Secure page | HTTPS | "Open the https:// link". Motion data needs HTTPS. |
| Motion | `requestPermission()` granted (iOS); events arriving (Android) | Denied: "Motion access is off for this site. Close the tab, reopen the link and allow." Offer "Record with Sensor Logger instead". Exact iOS retry path: T3. |
| Sample rate | median of `1000/Δ event.timeStamp` over 3 s (overnight deviation: `event.interval`'s unit has differed across browsers; it is stored raw and shown on `/debug`) | **≥ 45 Hz** green. **25-45 Hz** amber "Low rate {hz} Hz: breakers only". **< 25 Hz** red: Record blocked (warnings still work). |
| Location | a fix with accuracy ≤ 20 m | No fix in 20 s: "Waiting for GPS". Accuracy > 30 m: amber. |
| Speed field | `coords.speed` non-null and ≥ 0 | Info, not a fail: "Speed computed from position". iOS can report negative or null speed. |
| Screen stays on | wake lock granted | "Set Auto-Lock to Never for this drive". |
| Sound | a beep and a clip play; user taps "I heard it" | "Turn off silent mode and raise the volume". Retry. |
| Mount | phone still within a small threshold for 3 s | "Mount the phone. Hand-held recordings are noisy." Override allowed in Record. |
| Hazard pack (Drive) | present with a build time | Older than 7 days: amber. Missing: blocked. |
| Offline ready (Drive) | service worker has cached app, pack, clips | "Not cached yet: keep signal on for 20 s". Shows bytes cached. |

### 6.3 Record `/record` [Tier 1; mini trace and pass counter Tier 2]
- Large timer and REC dot. Live chips: `{hz} Hz` · `GPS ±{m} m` · `{kmh} km/h` · heading · `Uploads: {queued}`.
- Mini trace: a scrolling 10 s sparkline of raw |a| minus its running median (no filter on the phone), so the passenger
  sees jolts.
- Passenger pad: **[Breaker]** (**[Pothole]** in Tier 2), **[1] [2] [3]**, **[Undo last]**.
- Pass counter when a known breaker is within 300 m, counted from GPS crossings with their speed: "B07 · northbound
  14 · 24 · 31 km/h · southbound 18 km/h". Hit or clean is shown only after upload. (Tier 2: the "need one more
  southbound > 25" hint.)
- States: offline ("Saving on phone"); GPS weak (amber, rows flagged); page hidden (on return, red banner "Recording
  paused {s} s"; the gap is stored as a gap, never interpolated); rate < 25 Hz (red chip); moving > 10 km/h (only the
  pad and the Stop long-press work; there is no tap-to-mute on this screen).

### 6.4 Drive (warning screen) `/drive`: specified in §7.

### 6.5 Hazard detail `/hazard/:id` [Tier 2, F15; Tier 1 is the pin popup in §5.5]
- Header: `B07 · Speed breaker`, a direction arrow, state pill (`CONFIRMED 0.97`).
- Advised speed, big, with the method line: "Shared slope, fitted from 5 passes (14-31 km/h)", "Table fallback" or
  "Not enough passes: says 'slow down'".
- Scatter: jolt vs speed per pass, fitted curve, comfort line and their crossing. Tooltip: drive, device, time.
- Severity bars 1-3. Tape data if measured (rise, length, photo, date).
- Trust timeline: one dot per pass (filled = hit, hollow = clean, grey = neutral) with the trust line, and the SIMULATED
  decay slider.
- Facts: first seen, last seen, passes, devices, vehicle classes, "Replay this pass".

### 6.6 Map `/map` [Tier 1, F21]
- Base map: MapLibre with OpenStreetMap raster tiles (Tier 1); the Amazon Location style is optional (see Build
  tiers). The user's position shows on a phone.
- Pins: breaker = hump glyph, bump = small triangle (pothole = dot, Tier 2). **Fill by severity grade:** 1 yellow
  `#FFD60A`, 2 orange `#FF9F0A`, 3 red `#FF3B30`, no grade (bump) grey. **Outline by state:** solid = Confirmed, dashed
  = Unconfirmed or Fading, Candidate hidden (debug toggle only). A small arrow shows direction. A legend names the
  three grades.
- Tier 2: road colour on driven 50 m bins (F17), with "grey = not driven yet".
- The map's attribution line ("© OpenStreetMap contributors"; the Amazon Location data providers if that style is used)
  stays visible in every take.

### 6.7 Replay `/replay`: specified in §15. Label mode: the minimal `/label` page in Tier 1; from Tier 1b, `/replay?mode=label` (internal). Both hide detections.

### 6.8 My drives `/drives` [Tier 1, with the uploader]
Date, km, vehicle, device, source (`pwa` / `sensor_logger`), state (`on phone` · `uploading 40%` · `processing` ·
`processed` · `failed: reason`), detections, new hazards. Tap → summary → "Open in Replay". "Export drive" downloads a
`.sba.zip` of the raw chunks (the escape hatch if an upload can never happen).

### 6.9 About `/about` [Tier 2; in Tier 1 the safety card and the README carry this]
Safety text, how it works (one diagram), prior art, data and privacy, accuracy so far (read from the results file, never
typed in), credits and licences.

---

## 7. The warning engine and voice

### 7.1 Layout (phone portrait, mounted) [Tier 1b, F12; Tier 1 shows the same digits, distance and label on a plain black screen, with no ring and no beeps]
```
┌──────────────────────────────┐
│ OFFLINE · GPS ±6m · NIGHT · हि│  status strip, small, 50% grey
│        ╭──────────────╮      │  amber ring; radius ∝ distance ÷ first-call distance
│       ╱                ╲     │  solid = confirmed, dashed = unconfirmed / fading
│      │       20         │    │  advised speed, ≥ 30% of viewport height
│      │      km/h        │    │  red if speed > advised + 3, green if ≤ advised
│       ╲   ▮▮▯   80 m   ╱     │  severity bars · distance rounded to 10 m
│        ╰──────────────╯      │
│          ⌒ SPEED BREAKER     │  glyph + label in the chosen language
│   you 34 km/h   then: pothole 600 m │
└──────────────────────────────┘
```
- **Cruise** (nothing within the first-call distance): black screen, current speed dim at centre, "Next: breaker
  1.2 km". No ring, no sound.
- **Approach:** the ring shrinks smoothly. GPS is 1 Hz, so distance is dead-reckoned between fixes from speed and
  re-anchored at each fix. Distance counts down in 10 m steps.
- **At hazard** (within 15 m): the ring collapses to a disc. Continuous beep if over the advised speed, silent otherwise.
- **Colour:** background `#000` in Night/Fog, `#111` in Day. Nothing bright white at night; the brightest element is amber
  at 90%. The web can't set screen brightness, so pre-flight suggests about 60% at night.

### 7.2 Timing by speed [Tier 1: bands, Day/Night reaction time, reminder; Tier 1b: Fog reaction time and beeps]
For a hazard with advised speed v_s, at current speed v (both m/s):
```
d_req = v·(t_react + t_clip + t_gps) + max(0, v² − v_s²)/(2·a) + 10 m
first-call band = the smallest of {100, 150, 200, 300} m that is ≥ d_req
```
- `t_react` = 1.5 s in Day/Night, **2.5 s in Fog** (fog changes behaviour, not just colours). DEFAULT.
- `t_clip` = per language, the longest first-call clip's `duration_ms` from the clip manifest (3.0 s DEFAULT until the
  clips are rendered; the table below uses 3.0 s). The timing test recomputes the band table from the manifest, so a
  slightly long clip (for example a Hindi one in Tier 2) changes the bands instead of forcing a re-wording. `t_gps` = 1.0 s, one stale
  fix. DEFAULT.
- `a` = 2.0 m/s², a comfortable slowdown, gentler than hard braking. A documented design choice.
- 10 m is the GPS margin. When a hazard has no advised speed, v_s = 15 km/h is used for timing only.

**Firing.** The band is re-chosen at every fix until the call fires, so speeding up moves the call earlier. The **spoken
distance is the largest band at or below the actual distance when the call fires**, so the spoken number never exceeds
the real distance.

**Worked values** for v_s = 20 km/h, as an example (computed from the formula):

| speed | Night: d_req → band | Fog: d_req → band | one 3 s clip covers | two languages back to back (6 s) |
|---|---|---|---|---|
| 20 km/h | 41 → 100 m | 46 → 100 m | 17 m | 33 m |
| 30 | 65 → 100 | 74 → 100 | 25 m | 50 m |
| 40 | 94 → 100 | 105 → **150** | 33 m | 67 m |
| 50 | 127 → 150 | 141 → 150 | 42 m | 83 m |
| 60 | 163 → 200 | 180 → 200 | 50 m | 100 m |
| 70 | 204 → 300 | 223 → 300 | 58 m | 117 m |
| 80 | 248 → 300 | 270 → 300 | 67 m | 133 m |
| 90 | 296 → 300 | 321 → over 300 | 75 m | 150 m |

**At 40 km/h for the Tier 1 table speeds** (§11.7; t_clip = 3.0 s; computed from the formula):

| advised speed v_s | Night: d_req → band | Fog: d_req → band |
|---|---|---|
| 25 km/h (grade 1) | 89.9 → 100 m | 101.0 → 150 m |
| 15 km/h (grade 2) | 97.6 → 100 m | 108.8 → 150 m |
| 10 km/h (grade 3) | 100.05 → **150 m** | 111.2 → 150 m |

The grade-2 Night margin is 2.4 m: a measured t_clip above about 3.2 s moves it to 150 m too. The F12 acceptance and
the video's 0:35 caption therefore use a grade-1 or grade-2 breaker.

What it decides:
- **One spoken language per setting** (Tier 1 has only English). Both languages back to back would cost 100 m at
  60 km/h.
- **Above about 85 km/h in Fog,** 300 m is too short. The call fires at 300 m, the beeps start at once, and the strip
  shows "HIGH SPEED: late warning". Stated in the limits.
- **At or below the advised speed** the first call still plays, with no reminder and soft ticks only.
- **Late first sight** (a hazard first becomes "ahead" inside 100 m, e.g. after a turn): the "ahead" clip (group F).
  Inside 30 m: beeps only.
- **Reminder** "Slow to {s}" plays once at 50 m if v > v_s + 5 km/h.

**Beeps** [Tier 1b]**:** 880 Hz, 80 ms, only while v > v_s + 3 km/h. Interval by time to hazard (TTH): > 6 s none; 6-4 s every 1.0 s;
4-2.5 s every 0.5 s; 2.5-1.2 s every 0.25 s; < 1.2 s continuous. At or below v_s: a soft 440 Hz tick every 2 s. Clips
duck the beeps; they never overlap.

### 7.3 The "ahead" test (one implementation in Python and one in TypeScript, sharing test vectors) [Tier 1]
For each hazard in the pack, with d = distance and Δ = bearing from the car to the hazard minus the car's course:
- along-track `d·cos Δ` is in (0, 350 m], cross-track `|d·sin Δ|` ≤ 25 m;
- the circular difference between the car's course and the hazard's heading is ≤ 45°;
- the hazard's state allows a warning (§10.5).

**Open conflict (overnight, owner to decide):** with cross-track ≤ 25 m a parallel service lane 20 m away is *not*
silent; the shared vector follows the rule as written and names the conflict.

Course comes from GPS. Below 5 km/h the last good course is kept. The opposite carriageway therefore stays silent (the
direction proof at 1:25). Each band fires once per hazard, debounced by hazard ID. (Overnight, owner to decide: the warner re-arms a hazard once it is 400 m away or 30 m
behind, so a second lap of the same loop warns again.) Test vectors: opposite carriageway,
a parallel service lane 20 m away, heading wrap 359°/1°, stationary car, reversing.

### 7.4 Trust and the warning [Tier 1 with the §10.8 score; the P thresholds are Tier 2]
| state (§10.8; Tier 2: §10.5) | Tier 1 rule | Tier 2 rule | voice | ring (1b) | screen word |
|---|---|---|---|---|---|
| Confirmed | s ≥ 1.5 | P ≥ 0.80 | full voice | solid | — |
| Unconfirmed (never confirmed) | 0.5 ≤ s < 1.5 | 0.50-0.80 | chime only | dashed | "possible" |
| Fading (was confirmed) | 0.5 ≤ s < 1.5 | 0.50-0.80 | chime only | dashed | "fading" |
| Candidate, Retired | s < 0.5 | P < 0.50 | none | none | — (Map debug only) |

UI copy, Tier 1: "Confirmed · 4 hits · 1 clean". Tier 2: "Trust 0.93 · 6 passes". Never "93% accurate".

### 7.5 Exception states (each is a candidate failure beat) [Tier 1b: No data, GPS weak, GPS back; the rest Tier 2]
| state | trigger | screen | voice (once) |
|---|---|---|---|
| No data | no driven coverage point (§14.7) within 200 m ahead (same direction, cross-track ≤ 25 m) for > 30 s | grey band "No hazard data on this stretch" | "No hazard data on this road. Drive carefully." (at most once per 2 km) |
| GPS weak | accuracy > 50 m or no fix for 5 s | amber chip, ring hidden, "Warnings paused" | "GPS weak. Warnings paused." |
| GPS back | accuracy ≤ 30 m for 3 fixes | chip clears | "GPS back. Warnings on." |
| Pack stale | pack older than 7 days | amber chip | "Hazard map is over a week old." (at start) |
| Offline | no network | `OFFLINE` chip only | none |
| Audio blocked | a clip's `play()` rejected | red banner "Tap once to enable sound" | none possible |
| Page hidden | visibility change | on return: "Warnings were off for {s} s" | none |

### 7.6 Voice clip set (pre-rendered, cached) [Tier 1: English, 53 clips; Tier 2 adds Hindi (F11) and potholes (F3)]
**Tier 1 renders 53 English clips:** groups A (24), B (6), D (7), E (4) and G (5), plus group F's 7 breaker clips. The 8 pothole
clips of group C and the 2 pothole lines of group F wait for F3. All 63 Hindi clips wait for F11. With both, the full set
below is 126. The clips are rendered once from the laptop by `make clips-polly` (a short boto3 script, STACK-LOCAL
§3.3); the voice state machine that renders them on AWS is parked in Tier 2.

**Voice:** Amazon Polly **Kajal, neural engine**, the same bilingual voice for en-IN and hi-IN, rendered in ap-south-1
(VERIFIED in AWS docs). MP3, 24 kHz. A fallback pack from macOS `say` (only if Polly is blocked at M0) uses the same
manifest and is labelled "local voice"; it never appears in the video.

**Numbers are written as words** in Hindi (Tier 2) so Polly never reads "150" in English: सौ, डेढ़ सौ, दो सौ, तीन सौ; दस,
पंद्रह, बीस, पच्चीस, तीस, चालीस.

**Spoken speed:** the largest value in {10, 15, 20, 25, 30, 40} that is ≤ the advised speed. An advised speed of 5 uses
the "slow down" clip and the screen shows "5 · crawl". Above 40, or with no advised speed, the clip says "Slow down".

| group | English template | Hindi template (draft until proof-listened) | dimensions | count |
|---|---|---|---|---|
| A Breaker first call | "Speed breaker in {d} metres. Slow to {s}." | "{d} मीटर आगे स्पीड ब्रेकर है। रफ़्तार {s} करें।" | d ∈ {100,150,200,300} × s ∈ {10,15,20,25,30,40} × 2 | 48 |
| B Reminder | "Slow to {s}." | "रफ़्तार {s} करें।" | 6 × 2 | 12 |
| C Pothole first call | "Pothole in {d} metres. Slow down." / "Deep pothole in {d} metres. Slow down." | "{d} मीटर आगे गड्ढा है। धीरे चलें।" / "{d} मीटर आगे गहरा गड्ढा है। धीरे चलें।" | 4 × 2 severities × 2 | 16 |
| D System | "Warnings on. Offline pack ready." · "No hazard data on this road. Drive carefully." · "GPS weak. Warnings paused." · "GPS back. Warnings on." · "Hazard map is over a week old." · "Recording started." · "Recording saved." | "चेतावनी चालू। ऑफ़लाइन डेटा तैयार।" · "इस सड़क का डेटा नहीं है। ध्यान से चलें।" · "GPS कमज़ोर है। चेतावनी रुकी है।" · "GPS वापस आ गया। चेतावनी चालू।" · "खतरों का नक्शा एक हफ़्ते से पुराना है।" · "रिकॉर्डिंग शुरू।" · "रिकॉर्डिंग सेव हो गई।" | 7 × 2 | 14 |
| E Breaker, no number | "Speed breaker in {d} metres. Slow down." | "{d} मीटर आगे स्पीड ब्रेकर है। धीरे चलें।" | 4 × 2 | 8 |
| F Late first sight | "Speed breaker ahead. Slow to {s}." · "Speed breaker ahead. Slow down." · "Pothole ahead. Slow down." · "Deep pothole ahead. Slow down." | "आगे स्पीड ब्रेकर है। रफ़्तार {s} करें।" · "आगे स्पीड ब्रेकर है। धीरे चलें।" · "आगे गड्ढा है। धीरे चलें।" · "आगे गहरा गड्ढा है। धीरे चलें।" | (6 + 3) × 2 | 18 |
| G Bump, class unknown | "Bump in {d} metres. Slow down." · "Bump ahead. Slow down." | "{d} मीटर आगे सड़क पर उभार है। धीरे चलें।" · "आगे सड़क पर उभार है। धीरे चलें।" | (4 + 1) × 2 | 10 |
| **Total voice clips** | | | | **126** (Tier 1: 53 English) |
| Non-voice | beep 880 Hz, tick 440 Hz, unconfirmed chime | Web Audio, with WAV fallbacks | | 3 |

**Clip rules:**
- Every first-call clip should be ≤ 3.0 s. Clips are measured after rendering; `t_clip` is then read per language from
  the manifest (§7.2), so no wording changes after sign-off.
- **Hindi (Tier 2, F11):** all 63 Hindi clips are rendered, but the native Hindi speaker signs off only on the clips the
  demo pack can emit: groups A, B, E and F with s taken from the frozen demo breakers' advised speeds, plus D and G
  (about 35 Hindi clips). Pothole clips can't play until F3 is built. Clips outside the subset stay labelled draft and
  are never filmed.
- `voice/manifest.json` lists id, language, text, voice, engine, duration_ms, bytes and sha256 for every clip, so the
  pack shows it was rendered by Polly.
- Writeup wording: "pre-rendered with Amazon Polly so it works offline". Never "live AI voice".

---

## 8. Detection algorithm
**[Tier 1 builds detector levels 0 and 1 with simple thresholds and a rigid mount. Level 2 (potholes, orientation
correction, the pitch channel) is Tier 2.]**

The detector is a **pure library**: arrays and a config in, records out. No file, network or clock access; `now` is
always an argument. The laptop and AWS call the same functions.

### 8.1 Signals recorded
**From `devicemotion`** (the web app):
| field | units | note |
|---|---|---|
| `accelerationIncludingGravity.{x,y,z}` | m/s² | **The primary signal.** Gravity is kept so orientation can be estimated. |
| `acceleration.{x,y,z}` | m/s² | Gravity removed by the OS. Nullable. Stored, not relied on. |
| `rotationRate.{alpha,beta,gamma}` | deg/s | Stored as `gz, gx, gy` (per W3C, alpha is about device z). Axis mapping verified by a hand-rotation test (DAY-1 MEASURE). Nullable. |
| `interval` | ms | The real rate (MDN). |
| `event.timeStamp` | ms, monotonic | The IMU clock. |

**From `geolocation.watchPosition`** (`enableHighAccuracy: true`, `maximumAge: 0`): latitude, longitude, accuracy (m),
speed (m/s, nullable; negative treated as null), heading (deg, nullable), `position.timestamp` (epoch ms), and
`performance.now()` at receipt.

**Backup recorder: Sensor Logger (iOS app).** Columns and units are DAY-1 MEASURE. The importer detects units itself:
median |accelerationIncludingGravity| near 1.0 means g, near 9.8 means m/s²; anything else is refused.

### 8.2 Clocks
The web app logs a `(Date.now(), performance.now())` pair every 10 s. Fit `t_epoch = t_mono + offset (+ drift·t_mono)` by
least squares. Drift over 50 ppm logs a warning (the clock jumped). A GPS fix is placed at `position.timestamp`, mapped
to the monotonic clock; the receipt time is not used.
**Overnight deviation:** the fit is piecewise. iOS can stop `performance.now()` while the page is suspended, so the pairs
are split wherever `Date.now() − performance.now()` jumps by more than 200 ms, and each piece is fitted on its own; the
recorder also logs a pair on every hide and show (`sba/core/detect/clocks.py`; LEARNINGS).

### 8.3 Resampling
| parameter | value | tag |
|---|---|---|
| rate | **50 Hz** if the measured raw rate is ≥ 45 Hz; **25 Hz** `lowrate` profile if 25-45 Hz (potholes off, own thresholds tuned on its own dev drive, reported separately) | DEFAULT |
| method | linear interpolation per channel onto a uniform grid | — |
| gaps | > 100 ms: samples flagged `interp`; > 500 ms: segment break (no event may span it) | DEFAULT |

Why 50 Hz (computed): at 30 km/h one sample is 17 cm of road. A 3.5 m hump at 30 km/h takes 0.42 s (21 samples). A
0.5 m pothole at 20 km/h takes 0.09 s (about 4.5 samples), so 50 Hz is the floor for potholes; 25 Hz is enough for
breakers.

GPS onto the grid: positions in local east-north metres around the drive's first fix, interpolated linearly. Speed from
`coords.speed`, else displacement over time (3-fix median). Heading from `coords.heading` when speed ≥ 2 m/s, else the
bearing of the last 3 s of displacement if ≥ 5 m, else held; interpolated as unit vectors. `dv/dt` is a central
difference over ±1 s, smoothed over 1 s. Samples more than 3 s from an accepted fix (accuracy ≤ 30 m) get
`gps_ok = false`; their events can never become hazards.

### 8.4 Orientation and filters
- **Gravity direction, Tier 1 (rigid mount):** one fixed direction per drive: the normalised median of
  `accelerationIncludingGravity` over samples with |dv/dt| < 0.5 m/s² and yaw rate < 5 °/s. Up = `accel_sign · ĝ`. If
  the 10 s median direction ever strays more than 10° from it, the drive is flagged `mount_moved` and is left out of
  every reported number (the fix is a firmer mount, or F25 in Tier 2). (Overnight, owner to decide: the code also drops a drive to level 0 when
  the still samples spread > 10° or total < 10 s; and `mount_moved` drives still create passes and trust, though
  `make prove` skips them.)
- **Gravity direction, Tier 2 (F25, orientation correction):** 4th-order Butterworth low-pass at **0.3 Hz** (DEFAULT),
  zero-phase, computed only from samples with |dv/dt| < 0.5 m/s² and yaw rate < 5 °/s, interpolated across the rest.
- **Vertical acceleration:** `a_v = a · û − |g|`, with |g| the drive's median norm.
- **Remount detector [Tier 2, F25]:** ĝ turns > 10° within 1 s, or |ω| > 100 °/s → mask 2 s before to 3 s after, re-estimate. Three
  or more in a drive downgrade its mount to `unknown`.
- **Forward axis (detector level 2) [Tier 2, F25]:** across braking/accelerating episodes (GPS |dv/dt| > 1.0 m/s² for ≥ 1.5 s, yaw rate
  < 5 °/s), the in-plane direction that best correlates with GPS dv/dt (Nericell's "virtual reorientation" idea).
  Accept only with ≥ 4 episodes and correlation ≥ 0.6; otherwise the drive stays at level 1. Gives pitch and roll rates.

| signal | filter | why |
|---|---|---|
| `a_v_hp` | Butterworth band-pass **0.5-20 Hz**, zero-phase | Removes residual gravity and drift |
| `a_v_lf` | low-pass 2 Hz | braking-pitch check |
| gyro | low-pass 15 Hz | engine buzz (Tier 2; Tier 1 uses the gyro only for the turning mask) |

**Never raise the high-pass above 0.5 Hz.** A 9.5 m hump at 15 km/h is crossed in 2.3 s (about 0.43 Hz); a 3.5 m hump at
20 km/h in 0.63 s (about 0.8 Hz). 0.5 Hz keeps realistic breakers above about 12 km/h.

### 8.5 Rejection masks (DEFAULT values) [Tier 1; the pitch channel Tier 2]
- **Too slow:** speed < 8 km/h → no level 0/1 detection (door slams, handling, parking).
- **Turning:** |yaw rate| > 15 °/s, or GPS heading change > 20° over 2 s → threshold ×1.5, event flagged `turn`.
- **Braking/accelerating:** |dv/dt| > 2.5 m/s² within ±1 s → flagged `braking`; kept only if ≥ 30% of the window's
  0.5-20 Hz energy is above 3 Hz (braking dive is slow; a road impact is not).
- **Orientation invalid** → dropped. **Stationary** (< 1 m/s for > 5 s) → excluded from the background statistic.
- **Low-speed pitch channel** (detector level 2; Tier 2; HYPOTHESIS): below 12 km/h a breaker shows a pitch swing. Kept only if D1
  shows peak |pitch rate| ≥ 6 °/s with a + − sequence within 1.5 × wheelbase/v on three crawled breakers.

### 8.6 Candidates and features [Tier 1: the level 0/1 rows; the level 2 rows and the echo Tier 2]
1. Background `σ_bg(t)` = 1.4826 × median absolute deviation of `a_v_hp` over the trailing 30 s, excluding the last 2 s
   and masked samples. **Overnight addition:** a window with < 10 s of unmasked samples (drive start, just after a
   stop) uses the drive-level MAD instead (`events.bg_min_history_s`; LEARNINGS).
2. Threshold `T = max(T_min, k_σ · σ_bg) · vehicle.k_thresh · (1.5 if turn)`, with `T_min` = 1.2 m/s², `k_σ` = 4.0
   (DEFAULT). `k_thresh`: car 1.0, auto 1.2, two-wheeler 1.5, bus 1.0 (DEFAULT).
3. Trigger `|a_v_hp| > T` (level 0 uses the band-passed norm).
4. Window: first trigger − 0.5 s to last + 0.5 s; triggers closer than `max(0.6 s, 1.3 × wheelbase/v)` merge, so front
   and rear axle hits stay one event. Longer than 3.0 s → `rough_stretch` (road quality only, never a hazard).
5. Event time `t_e` = the **first** trigger (the front-axle hit).

| feature | definition | detector level |
|---|---|---|
| `jolt_peak` | max \|a_v_hp\| in the window (m/s²) | 1+ |
| `jolt_front` | max \|a_v_hp\| in the first 0.6 × wheelbase/v s after t_e; **the jolt used for severity** (`jolt_peak` if the hump smears) | 1+ |
| `jolt_rms` | RMS of a_v_hp over the window | 1+ |
| `dur_s`, `hit_len_m` | time above 0.5 T in the first-hit cluster; × v = apparent length along the road. **Overnight deviation, pending the owner's accept/revert:** the cluster runs from the run containing t_e until the rear axle arrives (t_e + wheelbase/v); ending it at 0.6 × wheelbase/v capped hit_len at ~1.47 m and made SIMULATED 15 km/h humps `bump_unknown` (LEARNINGS) | 1+ |
| `echo_lag_s`, `echo_score`, `echo_wb_m` | second envelope-autocorrelation peak in [0.7, 1.4] × wheelbase/v; its height ratio; lag × v | 0+ (computed in Tier 2 only) |
| `hf_frac` | energy share above 8 Hz | 1+ (off at 25 Hz) |
| `polarity` | sign of the first excursion beyond 0.5 T on a_v low-passed at 20 Hz minus the prior 2 s median (**not** on a_v_hp: a zero-phase high-pass adds an opposite lobe before a pulse) | 2 |
| `pitch_peak`, `roll_peak`, `roll_ratio` | max \|pitch rate\|, max \|roll rate\|, roll ÷ max(pitch, 1 °/s) | 2 |
| `speed_mps`, `heading_deg`, `gps_acc_m`, `sigma_bg`, `flags` | at t_e | all |

### 8.7 Breaker vs pothole [Tier 1: the level 0/1 rules; the level 2 split Tier 2, F3]
**The double hit does not split them on its own.** A pothole under one wheel track is also hit front then rear, after
wheelbase ÷ speed. And a hump longer than the wheelbase smears the two hits into one. So the echo is a **consistency
check**: an echo with `echo_wb_m` within ±25% of the vehicle's wheelbase is +1 evidence of a road feature (a phone knock
has none); no echo is no penalty. HYPOTHESIS check on D1: is the echo visible on short breakers at 10-30 km/h?

What does split them (physics): breakers span the lane (pitch dominant, low roll), push the body **up** first, are
long (≥ 1 m) and smooth (low `hf_frac`); potholes sit under one wheel track (roll spike), drop **down** first, are short
(≤ 0.8 m) and sharp.

**Rules v1** (all thresholds DEFAULT, tuned on D1, then frozen):
```
level 0:  class = bump
level 1:  breaker      if hit_len_m ≥ 1.0 and hf_frac < 0.35                 (Tier 1)
          bump_unknown otherwise           (a pothole-looking event is reported as bump_unknown at level 1)
level 2:  breaker      if roll_ratio < 0.5 and (polarity = +1 or hit_len_m ≥ 1.0)
          pothole      if roll_ratio ≥ 0.8 or (polarity = −1 and hit_len_m < 0.8)    (Tier 2, F3)
          bump_unknown otherwise
class_conf = share of the §8.7 cues that agree with the chosen class
```
- `bump_unknown` merges with either class and is warned as "bump ahead" (group G). It never gets an advised speed.
- **Rumble strips** (≥ 3 triggers 0.3-1.5 m apart along the road) → `rumble`: merged, never spoken, never a false alarm.
  **Overnight deviation, pending the owner's accept/revert:** also requires `hf_frac` ≥ 0.35, because a smooth hump's
  entry, centre and exit lobes met the spacing rule in SIMULATED runs and were silenced (LEARNINGS). Rumble is therefore
  off at 25 Hz.

**Detector levels** (not the same as build tiers):
| level | needs | claims allowed |
|---|---|---|
| 0 magnitude | accelerometer only, no stable gravity (loose phone, CRAWDAD) | "bump detected" only |
| 1 gravity-aligned | + stable gravity estimate | breaker detection, severity, advised speed |
| 2 vehicle frame | + gyro + accepted forward axis | breaker vs pothole split |

The level is computed per drive and stored on every detection (`level`). Results are reported per level.

**Small model [Tier 3; PLAN K13]:** logistic regression on the features plus ln v, adopted only if its breaker F1
beats the rules by ≥ 0.05 on held-out drives with no loss of precision. No deep model, no SageMaker.

### 8.8 Mounts and vehicles [Tier 1: rigid mount, car; the other rows matter from Tier 2]
| mount | used for | trust weight `w_mount` |
|---|---|---|
| `rigid` (dash/windscreen suction mount) | all demo and evaluation drives | 1.0 |
| `seat` / cup holder | robustness runs only | 0.5 |
| `hand` / `unknown` | recorded, never merged | 0 |

Vehicles: car (wheelbase 2.45 m DEFAULT, set per car), auto (2.0 m), two-wheeler (1.3 m; roll features off because
two-wheelers lean; `w_vehicle` = 0.7), bus (5.5 m DEFAULT, not measured: published 9-12 m city buses are
4.9-6.3 m, `docs/evidence/bus-wheelbase-sources.md`). Advised speeds are fitted per vehicle class and never mixed.

---

## 9. Location, direction and clustering

### 9.1 Event location [Tier 1; snapping Tier 2]
Interpolate the GPS track at t_e. Shift forward along the heading by `v × Δ_lag` (GPS lag, DEFAULT 0 s until measured).
Tier 1 keeps the raw point. Tier 2 also snaps it (§9.2), keeping both raw and snapped points.

**GPS lag estimate (on D1, if time):** for breakers passed both ways, with along-road positions c_fwd and c_rev (both measured in the forward
direction) and mean speed v̄: `Δ_lag = (c_rev − c_fwd) / (2 v̄)`, median over breakers. Under 0.3 s → keep 0. Over 2 s →
suspect the clock mapping, not the GPS.

### 9.2 The corridor and snapping [Tier 2, F26; Tier 1 uses raw GPS + heading: the "off the corridor" rule below is the Tier 1 rule everywhere]
- OSM ways for the demo corridor are fetched once from the Overpass API and committed as `data/roads/corridor.geojson`
  (ODbL attribution in the README). Each way is split into **50 m bins per direction**: `seg_id = way_id:dir:bin`.
- **Nearest edge** (both backends): the nearest way edge within 25 m whose bearing is within 45° of the travel heading,
  so a closer service lane or opposite carriageway can't win. Output: snapped point, `seg_id`, chainage, offset.
- **On AWS**, Amazon Location SnapToRoads runs first (TravelMode Car, SnapRadius 30 m, Heading/Speed/Timestamp sent,
  points with Confidence < 0.5 keep their raw position), then the same nearest-edge step adds `seg_id`.
- **Off the corridor** (e.g. a friend's drive elsewhere, CRAWDAD): no `seg_id`; clustering falls back to straight-line
  distance ≤ 15 m plus the heading test.

### 9.3 Direction [Tier 1]
- Hazard heading = circular mean of its members' headings.
- Same direction: circular difference ≤ 45°. Opposite: ≥ 135°. Between: never matched (junction cross-traffic).
- A breaker spanning both carriageways is **two hazards**, each with its own trust.
- `dir8 = floor(((heading + 22.5) mod 360) / 45)` is an index hint only; matching always uses the circular test.

### 9.4 Clustering detections into hazards [Tier 1 by straight-line distance; by chainage in Tier 2]
**Tier 1:** a detection joins an existing hazard if: same direction (§9.3); straight-line distance between the raw
positions ≤ **15 m** (DEFAULT); classes compatible (breaker never with pothole; `bump_unknown` with either). The nearest
qualifying hazard wins; otherwise a new hazard is created. Hazard position = the median of the members' latitudes and
longitudes.

**Tier 2 (with the corridor, F26):** same direction; same or adjacent way; along-road chainage difference ≤ 15 m.
- Lookup reads the geohash-6 cells that the point ±20 m touches (usually 1, at most 4).
- Why 15 m: GPS at 1 Hz moves 8.3 m between fixes at 30 km/h, and city error is 5-10 m (HYPOTHESIS; measured as
  location error in §13). Two real breakers closer than 15 m (paired school humps) merge; listed as a limit.
- Tier 2 hazard position = weighted median of member chainages. Hazard class (both tiers) = majority (`class_votes`).

---

## 10. Trust score
**[Tier 1 uses the pass-count score in §10.8. §10.1 and §10.4 apply to both tiers. §10.2, §10.3, §10.5-§10.7 are
Tier 2 (F4b).]**

### 10.1 Passes [both tiers]
A pass is recorded when a drive's processed track goes by a hazard and:
- **direction** matches (≤ 45°);
- **proximity:** Tier 1: the raw track's closest approach to the hazard is ≤ 12 m, and the crossing time is the time of
  closest approach. Tier 2: the snapped chainage crosses the hazard's chainage on the same way, and the raw track is
  ≤ 12 m to the side;
- **continuity:** no segment break and `gps_ok` within ±3 s of the crossing; (overnight, owner to decide: the code requires
  accuracy ≤ 30 m on every fix within ±3 s, which is stricter)
- **quality:** `orient_ok` and detector level ≥ 1.

Key: `(hazard_id, drive_id, crossing_seq)`, where `crossing_seq` numbers repeat crossings within one drive. **Every pass
stores its speed and its jolt** (the max |a_v_hp| around the crossing, §11.1), whatever the outcome.

**Order of steps (no circularity).** The match step stores only the raw facts of each pass: detected or not, speed,
jolt, GPS accuracy. Next the severity step (Tier 1: the §11.7 table; Tier 2: the §11 fit) runs over passes of
breaker-class hazards, without needing trust. Last, the trust fold assigns each pass its outcome below. Per drive and in
the rebuild alike: **match → severity → trust → publish**. In Tier 1 the first three run inside one `merge` step.

**Outcomes:**
- **Hit:** a detection of a compatible class within 15 m (Tier 1: straight-line; Tier 2: chainage). It is the merge
  radius, so a hit never also spawns a duplicate.
- **Clean:** no detection, **and** speed ≥ 12 km/h, **and** GPS accuracy ≤ 15 m, **and** (Tier 2 only), once the breaker
  has a fit, the fit predicts a jolt ≥ 1.5 m/s² at that speed (DEFAULT). The last rule keeps a gentle crawl over a gentle
  breaker neutral.
- **Neutral:** everything else. A driver who was warned and crawled over a breaker must never lower its trust.

### 10.2 Update rule: tempered log-odds [Tier 2, F4b; Tier 1 uses §10.8]
Each pass adds `w × LLR` to `L = logit P(real)`:
```
LLR_hit   = ln( r / f )
LLR_clean = ln( (1 − r) / (1 − f) )
w = w_mount × w_vehicle × w_dup
```
- **r** = per-pass recall at ≥ 12 km/h, measured on the labelled drives, per class.
- **f** = the **re-fire rate**: the chance that a spot that already fired falsely fires again on the next pass. Manholes
  and expansion joints re-fire, so passes are not independent evidence. This is what keeps a manhole from reaching 0.99
  after five passes. Measured as: false-alarm spots that fired again ÷ later passes over false-alarm spots. Its n is
  stated wherever it is quoted.
- **Contributor key:** `drive_id` in evaluation and demo; `(device_id, local date)` in the product. `w_dup` = 1.0 for a
  contributor's first pass over a hazard, 0.5 for later ones. Per-contributor cap: Σ|w × LLR| ≤ 2.5 per hazard.

| parameter | breaker | pothole | tag |
|---|---|---|---|
| r | 0.80 | 0.50 (drivers steer round potholes they see, so a clean pass is weak evidence) | DEFAULT → measured |
| f (re-fire) | 0.15 | 0.15 | DEFAULT → measured |
| LLR_hit | +1.67 | +1.20 | computed |
| LLR_clean | −1.45 | −0.53 | computed |
| L at creation (the creating hit) | logit(p1), p1 = measured per-pass precision; DEFAULT 0.60 → +0.41 | same | DEFAULT → measured |
| clamp | L ∈ [−3.0, +4.5] (P 0.047 … 0.989) | same | DEFAULT |

**Worked sequence** (breaker, every pass from a different drive, w = 1):

| event | L | P(real) | state |
|---|---|---|---|
| created (hit 1) | 0.41 | 0.60 | Unconfirmed: chime |
| hit 2 | 2.08 | 0.89 | **Confirmed: speaks** |
| hit 3 | 3.75 | 0.977 | Confirmed |
| hit 4 | 4.50 (clamped) | 0.989 | Confirmed |
| clean 1 | 3.05 | 0.955 | Confirmed |
| clean 2 | 1.60 | 0.83 | Confirmed |
| clean 3 | 0.15 | 0.54 | Fading: chime |
| clean 4 | −1.30 | 0.21 | Candidate: silent |
| clean 5 | −2.75 | 0.06 | Retired |

So a repaired breaker stops speaking after 3 clean passes. Intents Go reportedly needed 10-19. A pothole falls more
slowly (6 clean passes take it from 4.5 to about 1.3), on purpose. With one recording holding two laps, the second lap's
hit counts half (L = 1.25, P = 0.78, still chime). That is why each lap is its own drive (decision C4).

### 10.3 Time decay [Tier 2, F4b; Tier 1 decays the score the same way, §10.8]
```
L(now) = L_floor + (L − L_floor) × 2^(−(now − t_last) / H)
```
| class | half-life H | L_floor | tag |
|---|---|---|---|
| breaker | 120 days (built, rarely removed) | −0.5 (P 0.38) | DEFAULT, HYPOTHESIS |
| pothole | 21 days (patched, or worse after rain) | −0.5 | DEFAULT, HYPOTHESIS |

- Decay is applied before each pass in the fold, and at read time with an injected `now`. No scheduled job is needed.
- The hazard pack ships `(L, t_last, H, L_floor)`, so **the phone applies the same decay offline**.
- **Deletion** (storage): the L written by the last pass (before any read-time decay, which pulls L up toward the
  floor) is ≤ −2.5, and there has been no hit for 60 days → `deleted`; kept for audit; its geofence (if built) removed.
- The decay half-lives are **not validated** in 4 days. The decay demo uses an advanced clock and says **SIMULATED
  TIME**. At these half-lives, 60 simulated days move a fresh pothole from 0.99 to about 0.55 and a breaker barely
  moves; the slider spans 0-365 days.

### 10.4 Derived, never accumulated [both tiers]
Trust is recomputed by **folding all of a hazard's passes in order of (time, drive_id, crossing_seq)**: decay to the
pass time, then add the pass. So a re-uploaded or re-processed drive (same pass keys) changes nothing, and arrival order
within a run doesn't matter. Matching itself does depend on order (a drive processed before a hazard existed has no clean
pass for it). The **rebuild** (clusters all detections from all drives, then scores every drive against the final hazard
set) fixes that, and every reported number and the seeded demo state come from a rebuild.

### 10.5 States [Tier 2 thresholds; Tier 1 thresholds in §10.8]
| state | rule | map | warns? |
|---|---|---|---|
| Candidate | P < 0.50 and not retired | grey (debug toggle) | no |
| Unconfirmed | 0.50 ≤ P < 0.80, never been ≥ 0.80 | dashed amber | chime |
| Confirmed | P ≥ 0.80 | solid amber | voice |
| Fading | 0.50 ≤ P < 0.80, has been ≥ 0.80 | grey-amber, "fading" | chime |
| Retired | P < 0.20 after ≥ 3 clean passes | hidden; detail page "probably removed or resurfaced" | no |

### 10.6 The fade beat [Tier 2; shown only if built]
A real breaker can't be removed in 4 days. So the fade is shown one of two ways, in this order:
1. A **real one-off false alarm** (e.g. a manhole hit once) that real clean passes push down.
2. A **seeded hazard**: a breaker record inserted at P = 0.98 at a spot with no breaker, which the real clean passes of
   the test drives lower. Captioned "seeded hazard, real clean passes", and excluded from every precision and recall
   number.

### 10.7 Calibration sanity check (reporting only) [Tier 2]
Bin merged hazards by P (0-0.5, 0.5-0.8, 0.8-0.95, 0.95-1) and report the real fraction per bin, with n. With 15-30
hazards this is coarse: "calibration sanity, n = X", never an ECE to two decimals.

### 10.8 Tier 1 trust: a pass count with time decay [Tier 1]
Tier 1 uses this instead of §10.2-§10.3 and §10.5. It keeps the §10.1 pass records and the §10.4 fold, so the log-odds
rule (F4b) drops in later by swapping one function.
- **Score s**, starting at 0 for a new hazard. Fold the hazard's passes in order of (time, drive_id, crossing_seq).
- **One vote per drive:** only a drive's first crossing of a hazard counts; later crossings in the same drive are neutral.
- **Decay first:** before each pass, a positive score decays toward 0: `s ← s × 2^(−Δt / H)`, with Δt the days since
  the previous pass and H = 120 days for breakers (DEFAULT, HYPOTHESIS; not validated in 4 days). A score at or below 0
  does not decay, so a retired hazard never drifts back.
- **Then add the pass:** hit → `s ← min(s + 1, 4)`; clean → `s ← max(s − 1, −2)`; neutral → no change.
- **At read time** the same decay runs from the last pass to `now` (injected), on the server and on the phone.
- **States** (the thresholds sit halfway between the integer steps, so a few hours or days of decay never flip a
  state):
  - Confirmed: s ≥ 1.5 (speaks).
  - Unconfirmed: 0.5 ≤ s < 1.5, never confirmed (chime only).
  - Fading: 0.5 ≤ s < 1.5, has been confirmed (chime only).
  - Candidate: s < 0.5 (silent; Map debug only).
  - Retired: s ≤ −1.5 after at least 3 clean passes (hidden).

**Worked sequence** (a breaker, each pass from a different drive on the same day, so decay is negligible):

| event | s | state |
|---|---|---|
| created (hit 1) | 1 | Unconfirmed: chime |
| hit 2 | 2 | **Confirmed: speaks** |
| hit 3 | 3 | Confirmed |
| hit 4 | 4 | Confirmed |
| hit 5 | 4 (capped) | Confirmed |
| clean 1 | 3 | Confirmed |
| clean 2 | 2 | Confirmed |
| clean 3 | 1 | Fading: chime |
| clean 4 | 0 | Candidate: silent |
| clean 5 | −1 | Candidate |
| clean 6 | −2 | Retired (hidden) |

- A breaker seen on one drive only chimes; a second drive makes it speak.
- **A repaired breaker stops speaking after 3 clean passes**, the same as the §10.2 log-odds rule. The cap at 4 is what
  makes it fade that fast.
- With no new passes, a breaker at s = 4 decays to 1.5 (the edge of speaking) after about 170 days (1.4 half-lives).
- **Limit** (into the README): a spot that falsely fires on two drives, such as a manhole, becomes Confirmed. Tier 2's
  re-fire rate is the fix. Until then the evaluation reports detections on manholes and joints separately (§13.2).
- **Stored:** each pass keeps `outcome`, `s_before` and `s_after`; each hazard keeps `s`, `t_last`, `half_life_d`,
  `state` and `ever_confirmed`. The pack carries `s`, `tl`, `H` and `ec`, with thresholds
  `{"speak": 1.5, "chime": 0.5}` (§14.7).

---

## 11. Advised speed and severity
**[Tier 1 uses the table in §11.7. §11.1-§11.4 are Tier 2 (F5b). §11.3's comfort line J\* = 3.0 m/s² is also Tier 1's
grading line. §11.5 is parked at the end of Tier 2.]**

### 11.1 The measurement per pass [Tier 2]
- Jolt `J` = `jolt_front` (front-axle peak; the rear depends on load). Speed `v` = GPS speed at the crossing.
- **Every qualifying pass gives a point, triggered or not.** Qualifying: a pass over a hazard classed breaker with at
  least 2 hits, at ≥ 5 km/h, detector level ≥ 1, no `braking` flag. Trust is not required, so the fit runs before the trust fold
  (§10.1); the voice still speaks a number only for Confirmed breakers. Neutral passes count here, though not for trust. Without a trigger, J is the max
  |a_v_hp| over `[t_c − (15 m / v) − 0.3 s, t_c + (15 m / v) + 0.6 × wheelbase/v]`, where t_c is the crossing time.

### 11.2 Model [Tier 2, F5b]
```
ln J = ln q_b + γ · ln(v / v_ref),     v_ref = 20 km/h
```
- `q_b` = the jolt this breaker gives at 20 km/h, its **severity number** (m/s²).
- `γ` = how fast jolt grows with speed. A body that followed a circular hump exactly would feel v²/R (γ = 2); suspension
  lowers it; SmartRoadSense fitted about 0.4 in amplitude for continuous roughness. **HYPOTHESIS:** breakers sit in
  [0.5, 2.0]. Start γ₀ = 1.0 (DEFAULT), replaced by the pooled fit once data exists.

**Fit (pooled within-breaker slope, so 3 passes per breaker are enough):**
```
x = ln(v/v_ref), y = ln J
γ̂ = Σ_b Σ_i (x_bi − x̄_b)(y_bi − ȳ_b) / Σ_b Σ_i (x_bi − x̄_b)²   over breakers with ≥ 2 passes and v_max/v_min ≥ 1.3
ln q_b = ȳ_b − γ̂ · x̄_b
```
- **No per-breaker slope.** With 3-5 passes per breaker it would be noise; every fitted breaker uses the pooled γ̂
  (method `pooled`).
- **Monotonicity guard:** γ̂ ≥ 0.3 with a bootstrap 90% interval (resampling breakers, B = 500, seed 17) excluding 0; each
  breaker with ≥ 3 passes needs Spearman ρ(v, J) ≥ 0. A breaker that fails uses the band table (§11.4). γ is clamped to
  [0.3, 2.0]. (Short sharp breakers may flatten with speed as the wheel skips the crest; HYPOTHESIS, expected above
  about 30 km/h, which our drives don't reach.)

### 11.3 Comfort line and advised speed [Tier 2, F5b; J\* = 3.0 m/s² is used by Tier 1 too]
**J\* is a convention, not a safety limit.** Source, in order:
1. **Ratings:** the spoken 1/2/3 after each breaker, transcribed into the labels. J\* = the midpoint between the max J
   of "1" passes and the min J of "2" passes, with at least 3 of each (no logistic fit).
2. **Before ratings:** J\* = 3.0 m/s² (DEFAULT). Basis: IRC:99-2018 Table 3.1 designs 10 cm circular humps so that v²/R at
   the design speed is 1.7-3.5 m/s² (20 km/h / 11 m → 2.8; 25 / 15 → 3.2; 30 / 20 → 3.5; 35 / 31 → 3.0; 40 / 53 → 2.3;
   45 / 80 → 1.95; 50 / 113 → 1.7; computed from the table, VERIFIED source). Phone body jolt is not kinematic v²/R, so
   this is a start only. ISO 2631 comfort bands are weighted RMS over an exposure, not a peak, so they are not used.

```
v_fit  = v_ref · (J* / q_b)^(1/γ)
v_cap  = max speed among this breaker's passes with J ≤ J*      (none: min observed speed − 5 km/h, floor 5)
advised = floor_to_5_kmh( min(v_fit, v_cap + 5 km/h) ),  clamped to [5, 40] km/h
```
- **Never advise more than 5 km/h above the fastest speed actually observed to be comfortable.** No extrapolation.
- **Uncertainty:** bootstrap over passes (B = 500, seed 17) gives an 80% interval, shown in Replay and the hazard JSON.
- **A number is spoken only if** n ≥ 2 passes and the 80% interval is ≤ 10 km/h wide. Otherwise the voice says "slow
  down", and the JSON has `advised_speed_kmh: null` with a reason.

**Severity grade** (one source of truth): advised ≥ 25 km/h → 1; 15-20 → 2; ≤ 10 → 3. With no advised speed: q_b < J\*
→ 1; J\* ≤ q_b < 1.6 J\* → 2; else 3. **Potholes** get the second rule only, with q from their hits at γ₀ = 1.0;
grade 3 is spoken as "deep pothole".

### 11.4 Fallback: the speed-band table [Tier 2, F5b]
For a breaker failing the guard: advised = the highest 5 km/h band in which every observed pass had J ≤ J\*. None → 10
km/h, flagged `band_table`. The README states how many breakers fell back.

### 11.5 Tape-measure check (the physical anchor) [parked at the end of Tier 2, F13]
Measure 6-8 demo breakers, in daylight, from the roadside, with a photo showing the tape:
- **Chord c:** length along the direction of travel, edge to edge.
- **Rise h:** at the crest, a straight plank across and a tape to the road; median of left track, centre, right track.
- Painted and signed: yes/no. Flat-top humps: ramp length and rise instead.

Derived: `R = c²/(8h) + h/2`; `a_kin = v_ref²/R`; IRC-equivalent speed `v_IRC` by log-linear interpolation of Table
3.1 (R → speed: 11 → 20, 15 → 25, 20 → 30, 31 → 35, 53 → 40, 80 → 45, 113 → 50), outside the table `v = √(2.8 R)` m/s;
flat-tops via Table 3.2 gradients (14% → 20, 12.5% → 25, 10% → 30, 7.5% → 35, 6% → 40).

| check | statistic | pass (HYPOTHESIS) |
|---|---|---|
| sensor severity vs shape | Spearman ρ(q_b, a_kin), n = 6-8 | ρ ≥ 0.64 (one-sided 5% critical value, n = 8) |
| advised vs IRC design speed | Spearman ρ(advised, v_IRC) and median difference | ρ > 0; difference reported |
| severity vs rise | Spearman ρ(q_b, h) | reported |

Labelled **"pilot, n = X, one car, one mount"**. The phone never claims to measure centimetres. Unmarked Bengaluru
breakers are expected to be sharper than IRC designs (v_IRC < 20 km/h): a finding, not an error.

### 11.6 Honest limits (into the README verbatim) [both tiers]
- **Tier 1:** the advised speed comes from a three-step table, not a per-breaker fit; it is coarse on purpose.
- The advised speed is per vehicle class and per suspension; we have data for one car.
- J\* is one person's comfort rating, not a safety threshold.
- With 3-5 passes per breaker at 10-30 km/h, the interval is wide; where it is too wide, the app says "slow down".
- One driver who learns the road doesn't pick speeds at random; the fit can't fully separate the breaker from the
  approach.
- Voice is English (en-IN, Amazon Polly Kajal), chosen for Bengaluru drivers. Kannada has no Polly voice (Tier 3). Hindi
  clips are built only after a native speaker signs them off (Tier 2).

If F11 is not built, the voice line above also goes under the README's "Not built".

### 11.7 Tier 1 severity and advised speed: the table [Tier 1]
Tier 1 uses this instead of §11.1-§11.4.
1. **Scale each hit's jolt to 20 km/h** with a fixed slope γ₀ = 1.0 (DEFAULT, HYPOTHESIS; §11.2 explains γ):
   `q_i = J_i × (20 km/h ÷ v_i)`. J = `jolt_front` (§8.6), v = GPS speed at the crossing. Only hits at 10-40 km/h count,
   so a crawl can't blow up the scaling. Why 1.0: a body that followed the hump exactly would give 2, suspension lowers
   it, and 1 is the middle guess. Tier 2 replaces it with the pooled fit.
2. **The breaker's severity number** `q_b` = the median of its `q_i`.
3. **Grade** against the comfort line J\* = 3.0 m/s² (§11.3 gives its basis):
   - q_b < J\* → grade 1 (mild);
   - J\* ≤ q_b < 1.6 J\* → grade 2;
   - q_b ≥ 1.6 J\* → grade 3 (severe).

   The two cut points are DEFAULTs. They are tuned on D1 so the grades agree with the spoken 1/2/3 ratings, then frozen
   with the other parameters.
4. **Advised speed from the grade:**

   | grade | advised speed | first call says |
   |---|---|---|
   | 1 mild | 25 km/h | "Speed breaker in {d} metres. Slow to 25." |
   | 2 | 15 km/h | "… Slow to 15." |
   | 3 severe | 10 km/h | "… Slow to 10." |

   All three speeds are in the clip set (§7.6). They match the grade rule in §11.3 (≥ 25 → 1; 15-20 → 2; ≤ 10 → 3), so
   F5b can replace the table without changing the grades' meaning. All three are DEFAULTs, checked against D1's ratings.
5. **A number is spoken only for a Confirmed breaker with ≥ 2 hits in the 10-40 km/h range.** Otherwise the voice says
   "slow down", and the hazard JSON has `advised_speed_kmh: null` with the reason `too_few_hits`.
6. **`bump_unknown` hazards get no number** ("Bump in {d} metres. Slow down.").

The hazard JSON records `severity.method = "table"` and `gamma_source = "default"`, so a Tier 2 fit shows up as a
different method, never as a silent change.

---

## 12. Road quality and routes [Tier 2: F17 road quality, F18 route toggle]

### 12.1 Per pass, per 50 m bin
RMS of a_v_hp band-limited to 1-15 Hz over the bin, excluding ±1.5 s around detections and masked samples; needs ≥ 30 m
of coverage at ≥ 15 km/h. Speed-normalised: `RQ = RMS / (v̄ / 30 km/h)^0.4` (DEFAULT; 0.4 is half of SmartRoadSense's
fitted power exponent, the conversion is ours).

### 12.2 Grade
Median RQ over passes in the last 90 days; one pass = `provisional` (dashed). Colours are **relative** percentiles of
the corridor (green < p50, amber p50-p85, red > p85), frozen with the config. No absolute calibration is claimed.

### 12.3 Route cards [Tier 2, F18, gated]
**Gate (before building F18):** one route-alternatives query on the demo origin and destination. If the two alternatives don't differ
by at least 2 breakers inside the driven corridor, the feature is cut and recorded in LEARNINGS.
```
cost = Σ_bins len_km · RQ_norm · 60  +  Σ_breakers (10 s × grade)  +  Σ_potholes(P ≥ 0.8) 8 s
```
More than 40% of a route undriven → "Not enough road data for this route" instead of a score.

---

## 13. Evaluation and proof protocol

### 13.1 Route and drives [Tier 1]
- **Route** (the owner picks it and plans the laps; the confirmed driver drives, the owner records from the passenger seat): one fixed Bengaluru loop, **3-4 km, low traffic** (a residential layout or campus roads), with **at least
  10 breakers** (about 20 directed hazards), driven both ways, including **≥ 2 hazards that exist in one direction
  only** (otherwise the direction check has n = 0). One lap takes about 10 minutes.
- **D1-D5 name sessions (groups of laps), not drives.** Each lap is its own drive (C4).

| session | when | purpose | recordings |
|---|---|---|---|
| D1 (dev) | S1, Fri 07:00-10:30: the first 2 laps each way | tune DEFAULTs (thresholds, grade cut points), test sync; GPS lag, echo and pitch checks only if time | 4 |
| D2-D4 (test) | S1: every later lap | frozen config; **every reported number**; demo breakers crossed at about 15 / 25 / 30 km/h | about 8-12 |
| D5 (test, night) | Sat 05:00-07:00, pre-dawn | the warning shot; night test data, scored if labelled | about 2 |
| re-drive reserve | Fri 16:00-19:00 | only if D1 shows a capture bug | new test laps |

- **The dev/test split is written into LEARNINGS before the first lap.** The test laps are recorded in the same session
  but not opened until after `make freeze-params`: the freeze rule holds because test data is unseen, not unrecorded.

- **Trust parameters** (Tier 2 only; Tier 1's count score has none to fit): r and p1 are set from D1; f from D1 only if
  D1 has ≥ 5 false-alarm spots with repeat passes, else 0.15. All three are re-measured on the test drives and reported,
  never fed back into the numbers they score.
- **Freeze:** after D1, `sba/params/frozen.json` is written and its hash recorded in `docs/LEARNINGS.md` with the time.
  Every reported metric prints the hash. A change after the freeze moves the drive used to justify it into "dev", and
  the README says so.
- **D1 is never in a headline number.**

### 13.2 Ground truth and the labelling rule (fixed before labelling) [Tier 1]
- **Video:** a second phone on the windscreen, 1080p30, audio on, started before the sensor phone.
- **Classes:** breaker (any raised transverse strip the front wheels visibly cross, painted or not); rumble (≥ 3 thin
  strips: never a false alarm, never a miss); pothole (a wheel visibly enters it; one steered around is
  `seen_not_crossed`, excluded from recall); other (manholes, expansion joints, rail crossings, raised drain covers: a
  detection on one is a **don't-care** for precision, counted separately as "N detections on manholes/joints").
- **Label time:** the frame where the front wheels reach the feature (±0.2 s).
- **Catalog:** each physical hazard gets a stable `catalog_id` from the first labelled drive; position = median synced
  GPS at label time over all passes; tape data merged in.
- **Blind labelling:** in the label page (Tier 1; Replay's label mode from Tier 1b), which hides detections. Keys: `b` breaker, `p` pothole, `r` rumble,
  `o` other, `s` seen-not-crossed, `1`/`2`/`3` rating heard on the audio. If a second person is available, they label
  one drive independently and agreement is reported (Cohen's κ, n).

### 13.3 Sync (tested on drive 1, not Friday night) [Tier 1]
Extract the video's audio, band-pass 100-2,000 Hz, take the envelope at 50 Hz, cross-correlate with the band-passed
acceleration norm within ±5 s of the expected offset. Accept if the peak is ≥ 3× the next-best peak ≥ 0.3 s away. The end
taps give drift: over 100 ms across the drive → linear correction. Fallback: a ±0.1 s nudge slider in Replay; the manual
offset is stored in the drive's `sync.json`.
**Overnight deviations (untuned DEFAULTs; LEARNINGS, CONTRACTS sync section):** each accelerometer axis is band-passed
before the norm; the tap search starts 0.25 s after the marker (the marker is the Yes/Stop touch); up to 4 double-tap
candidates are tried, earliest accepted wins; the double tap's own echo is not counted as the "next-best peak" (a
clean double tap otherwise scores about 2 and the 3× rule refuses every one); the drive time axis is wall time through
the piecewise clock (§8.2), so labels survive a page suspension; the manual nudge lives in the `/label` page.

### 13.4 Matching and metrics [Tier 1: per-pass breaker precision and recall + the direction check; the rest Tier 2]
**Per pass (time, on the synced clock):** a detection matches a label if |t_det − t_label| ≤ **1.0 s**, one-to-one,
greedy by smallest gap. A second detection on one label is a false alarm (duplicate). **Tier 1 reports:** breaker
precision and recall with n and **Wilson 95% intervals**; detections on manholes and joints, counted separately; the
direction check below. **Tier 2 adds:** the ±2.0 s sensitivity check; per class and "any hazard"; a confusion matrix;
false alarms per km; splits by detector level, speed band (< 15, 15-25, > 25 km/h) and day/night.

**After merge (space, the map product) [Tier 2, F16]:** a hazard with P ≥ 0.8 matches a catalog entry with the same direction within
**20 m** along the road. Precision = share of P ≥ 0.8 hazards that are real; recall = share of crossed catalog hazards at
P ≥ 0.8. Location error: median and p90, raw and snapped.

**Precision and recall vs passes (the curve) [Tier 2, F16]:** for k = 1 … K test passes per direction, 50 random ordered
subsets (seed 17); run the rebuild from empty with `now` = the last pass time and **`bootstrap=False`** (trust needs
only the point fit for the clean rule; the bootstrap only gates speaking a number); plot mean and 10-90% band. The full
bootstrap runs once, on the final rebuild. `report.md` prints the elapsed time. On the plot:
"passes from one car and one or two phones are not independent; this curve is optimistic for a real crowd".

**Other checks:** direction [Tier 1] (warnings that would fire on opposite-direction passes over one-way hazards: target
0); warning lead [Tier 2] (replay the warning engine on each test drive's GPS; share of confirmed hazards with first call
≥ 100 m); severity [Tier 1: grade vs the spoken rating, as a count table; Tier 2: Spearman of q_b vs rating, the tape
checks, how many breakers fell back to the band table].

### 13.5 Targets (stated in advance, reported whatever happens) [Tier 1: the two per-pass rows]
| metric | target | basis |
|---|---|---|
| per-pass breaker recall (≥ 12 km/h, detector level ≥ 1, rigid) | ≥ 0.80 | HYPOTHESIS: a mounted modern phone at 50 Hz should beat Nericell's 2008 per-pass figures |
| per-pass breaker precision | ≥ 0.75 | same |
| after-merge precision (k ≥ 3) [Tier 2] | ≥ 0.90 | the trust score's purpose |
| pothole [Tier 2] | reported, no target | dodged, short, few |
| median location error [Tier 2] | ≤ 10 m | GPS 1 Hz |

If recall misses at Gate 1 (Friday 22:00): report the miss as measured. The small model (§8.7) is Tier 3. If precision
misses: raise k_σ, on dev data only, before the freeze. **Targets never move.**

### 13.6 `make prove`: the one-command proof [Tier 1, F2b; replay bundles Tier 1b; plots Tier 2]
```
make prove                 # all test drives, rebuild mode
make prove DRIVE=<id>      # one drive: prints exactly what the Replay shows for it
```
- **Needs:** Python 3.12 and the repo's own dependencies. **No AWS, no network, no secrets.** Runs on committed data:
  labelled test drives (Parquet, cropped), the catalog, labels, sync offsets, the route polygon (the corridor in Tier 2).
  Drives marked `simulated: true` are refused: with no labelled real test drive, `make prove` prints "no labelled
  real test drives yet", writes nothing to `results/prove/` or `data/expected.json`, and exits 0 (so the pre-push hook
  stays green until Friday's labelled laps exist).
- **Deterministic:** `now` = the last fixture time, seed 17; prints the params hash and git SHA. Target < 60 s (in
  Tier 2, the curve's rebuilds skip the bootstrap, §13.4).
- **Outputs** in `results/prove/`: `metrics.json` (every Tier 1 number in §13.4-13.5 with n and Wilson interval),
  `report.md` (the README quotes it verbatim), and `replay/<drive>/` (Tier 1b), **the exact files the Replay page
  loads**. Tier 2 adds `pr_vs_passes.png`, `advised_<hazard>.png` and `tape_vs_sensor.png`.
- **Regression gate:** compares with `data/expected.json`; exits non-zero if a headline metric moves more than ±0.02 or a
  count changes. A git pre-push hook runs it (no CI).
- Related: `make prove-sim` (synthetic plumbing tests, SIMULATED, never quoted as accuracy); `make prove-crawdad` (§13.7,
  Tier 2);
  `make parity` (local vs AWS, in AWS-MIGRATION.md).

### 13.7 CRAWDAD jiit/accelerometer [Tier 2, F20; 2 h time-box, only if the download works]
CC BY 4.0, 40 traces, 678 km, Delhi, labelled speed-breaker events (IEEE DataPort, free login). Use the measurer phones'
accelerometer columns; never the marker phone (hand movement). DAY-1 MEASURE: its sampling rate, and whether marker and
measurer share a clock (if not, drop the check). Level-1 detector, frozen config, only `k_thresh` set per vehicle type;
match ±2.0 s. Reported as "different city, 2012 phones, no gyro, no retuning". Data path from an env var; not committed.

---

## 14. Data model
All JSON carries `"schema": "sba.<name>/<n>"`. Time is epoch ms unless suffixed `_mono_ms`. Distances m, speeds m/s,
accelerations m/s². km/h appears only in fields suffixed `_kmh`. Every record carries `provenance`: `real`,
`open-data` or `SIMULATED`. Storage keys and table layout are in STACK-LOCAL.md §4.

### 14.1 Drive (`raw/<drive_id>/drive.json`, and a store item)
```json
{
  "schema": "sba.drive/1",
  "drive_id": "01JF8Q…",                 // ULID made on the phone at Start
  "device_id": "d_9f…",                   // random per install; no name, no number
  "source": "pwa",                        // pwa | sensor_logger | crawdad | synthetic
  "provenance": "real",
  "platform": "ios-safari", "app_version": "0.3.1", "accel_sign": 1,
  "vehicle": {"class": "car", "wheelbase_m": 2.45, "label": "hatchback"},
  "mount": "rigid",                       // rigid | seat | hand | unknown
  "started_at": 1797530000000, "ended_at": 1797530900000,
  "imu_rate_hz_measured": 59.8,
  "clock_pairs": [[1797530000000, 1234.5]],   // [epoch_ms, mono_ms] every 10 s
  "n_chunks": 15,
  "markers": [{"t_mono_ms": 2100.0, "type": "sync_tap"}, {"t_mono_ms": 900100.0, "type": "sync_tap"}],
  "privacy_trim_m": 300,                  // 0 when "start is on the test route"
  "passenger_labels": [{"t_mono_ms": 30500.0, "type": "breaker"}, {"t_mono_ms": 31900.0, "type": "rating", "value": 2}],
  "client_log": [],                       // permission results, wake-lock losses, audio unlock state
  "status": "uploading"                   // uploading | uploaded | processing | done | failed
}
```

### 14.2 Raw chunk (`raw/<drive_id>/chunk-<seq:05>.json.gz`, 60 s each)
Columnar: `imu {t_mono_ms[], ax[], ay[], az[], lax[]|null, lay[], laz[], gx[]|null, gy[], gz[], interval_ms[]}` and
`gps {t_epoch_ms[], t_recv_mono_ms[], lat[], lon[], acc_m[], speed_mps[]|null, heading_deg[]|null}`. Uploaded
idempotently by `(drive_id, seq)`; queued on the phone when offline. Estimated ~80 KB gzipped (UNVERIFIED until the first
real drive).

### 14.3 Processed drive (`derived/<drive_id>/imu50.npz` + `track.json`)
50 Hz columns: `t_ms, a_v_hp, a_v_lf, w_yaw, w_pitch, w_roll, speed_mps, dvdt_mps2, lat, lon, heading_deg, seg_id,
chainage_m, mask` (bits: gps_ok, orient_ok, turn, braking, slow, interp, segment_break). `seg_id` and `chainage_m` are
null in Tier 1 (no corridor). Metadata: detector level, forward-axis correlation (Tier 2), GPS lag.

### 14.4 Detection (`derived/<drive_id>/detections.json`, a list)
```json
{"schema": "sba.detection/1", "det_id": "<drive_id>:<n>", "drive_id": "…", "device_id": "…",
 "vehicle_class": "car", "mount": "rigid", "level": 1, "t_ms": 1797530123456,
 "lat": 12.97, "lon": 77.59, "snapped_lat": 12.97, "snapped_lon": 77.59, "snap_conf": 0.92,
 "seg_id": "way123:f:14", "chainage_m": 712.4, "heading_deg": 84.0, "speed_mps": 6.1, "gps_acc_m": 6.0,
 "class": "breaker", "class_conf": 0.75,
 "features": {"jolt_peak": 4.1, "jolt_front": 3.6, "jolt_rms": 1.2, "dur_s": 0.31, "hit_len_m": 1.9,
              "echo_lag_s": 0.41, "echo_score": 0.46, "echo_wb_m": 2.5, "hf_frac": 0.22, "polarity": 1,
              "pitch_peak": 9.8, "roll_peak": 2.1, "roll_ratio": 0.21, "sigma_bg": 0.31},
 "flags": [], "detector_version": "git:abc1234", "params_hash": "sha256:…", "provenance": "real"}
```

### 14.5 Pass (store item)
```json
{"schema": "sba.pass/1", "hazard_id": "hz_tdr1y7_01JF…", "drive_id": "…", "crossing_seq": 1,
 "device_id": "…", "t_ms": 1797530123456, "speed_mps": 6.1, "jolt": 3.6,
 "lat": 12.9712, "lon": 77.5946, "heading_deg": 84.0, "gps_acc_m": 6.0,
 "outcome": "hit", "det_id": "…", "w": 1.0, "llr": 1.67, "L_before": 0.41, "L_after": 2.08}
```
`L_before`/`L_after` are written by the fold, so Replay and the video can show the score climbing pass by pass. **Tier
1** writes `s_before`/`s_after` (§10.8) in their place and has no `w` or `llr`. In Tier 1 a detection's `snapped_*`,
`snap_conf`, `seg_id` and `chainage_m` are null, and the level 2 features are absent.

### 14.6 Hazard (store item and API body) [the example is the Tier 2 shape; Tier 1 differences below it]
```json
{
  "schema": "sba.hazard/1", "hazard_id": "hz_tdr1y7_01JF…",
  "gh6": "tdr1y7", "heading_deg": 83.5, "lat": 12.9712, "lon": 77.5946,
  "seg_id": "way123:f:14", "chainage_m": 711.9,
  "class": "breaker", "class_votes": {"breaker": 4.0, "pothole": 0.0, "bump_unknown": 0.5},
  "L": 3.75, "t_last": 1797620000000, "half_life_d": 120, "L_floor": -0.5,
  "p_real": 0.977, "state": "confirmed", "ever_confirmed": true,
  "n_hit": 3, "n_clean": 0, "n_neutral": 1, "n_devices": 2,
  "first_seen": 1797530000000, "last_seen": 1797620000000,
  "severity": {"q_mps2": 3.9, "gamma": 1.1, "gamma_source": "pooled", "n_fit": 4,
               "speed_range_kmh": [12, 29], "J_star": 3.0, "J_star_source": "default",
               "advised_speed_kmh": 15, "advised_ci80_kmh": [10, 20], "grade": 2,
               "method": "pooled", "reason": null},          // method: pooled | band_table | none
  "tape": {"chord_m": 2.1, "rise_m": 0.11, "radius_m": 5.07, "a_kin_mps2": 6.1, "v_irc_kmh": 13.5, "painted": false},
  "status": "active",                                       // active | deleted
  "provenance": "real", "params_version": "p3", "version": 7
}
```

**Tier 1 differences:** `L`, `L_floor` and `p_real` are replaced by `s`, `half_life_d` and `state` (§10.8);
`severity` holds `{"q_mps2", "gamma": 1.0, "gamma_source": "default", "J_star": 3.0, "grade", "advised_speed_kmh",
"method": "table", "reason"}` (§11.7); `seg_id` and `chainage_m` are null; `tape` is absent.

### 14.7 Hazard pack (`pub/packs/<region>/latest.json`; the phone's only data source while driving) [the example is the Tier 2 shape]
```json
{
  "schema": "sba.pack/1", "version": "2026-12-19T09:12:03Z-7f3a", "params_version": "p3",
  "generated_at": "2026-12-19T09:12:03Z", "thresholds": {"speak": 0.8, "chime": 0.5},
  "hazards": [
    {"id": "hz_tdr1yr_01JF8Q…", "t": "breaker", "lat": 12.97211, "lon": 77.59384, "hd": 184,
     "sev": 3, "v": 20, "L": 3.31, "tl": 1797620000000, "H": 120, "Lf": -0.5, "ec": true, "n": 5}
  ],
  "coverage": [[12.97230, 77.59380, 184], [12.97180, 77.59390, 4]]
}
```
`v` is null when no number may be spoken. `ec` = ever confirmed (for Fading). A loop of 8 km both ways is about 320
coverage entries: a few KB.

**Tier 1 pack:** each hazard carries `s` in place of `L` and `Lf` (`tl`, `H`, `ec`, `sev`, `v`, `n` stay), and
`thresholds` is `{"speak": 1.5, "chime": 0.5}`. **`coverage`** (Tier 1b, for "no data") lists driven points with their
heading: every drive's track sampled every 50 m, de-duplicated within 25 m and 45°. In Tier 2 it becomes the midpoints of
driven 50 m corridor bins.

### 14.8 Ground truth (committed)
- `data/drives/<drive_id>/labels.csv`: drive_id, pass_dir (fwd/rev), t_video_s, t_ms (after sync), catalog_id, class
  (breaker/pothole/rumble/other/seen_not_crossed), rating (1-3 or empty), labeller, note.
- `data/catalog.csv`: catalog_id, class, lat, lon, applies_dir (both/fwd/rev), chord_m, rise_m, ramp_m, painted, photo
  (the tape columns stay empty unless F13 is built).
- `data/drives/<drive_id>/sync.json`: offset_s, drift_ppm, method (xcorr/manual), peak_ratio.

---

## 15. Judge Replay (`/replay`) [Tier 1b, F8: the simple Replay; Tier 2, F8b and F16: the rest]
**Purpose:** anyone, at any hour, sees one real labelled drive and can check every detection. It is the video's proof
beat and the README's 90-second route.

**Tier 1b, the simple Replay (F8):**
- Header: drive picker · REAL DRIVE · date and time IST · Bengaluru · vehicle · phone · measured Hz, and the drive's
  numbers read from `eval.json` ("this lap: {tp} of {n} breakers found, {fp} false alarms · `make prove DRIVE=<id>`").
- Dashcam video (640×360, ±0.1 s sync) beside the map (path, car dot, hazard pins in the §6.6 colours).
- A full-width uPlot trace (band-passed jolt and speed, detections ●) on one shared playhead.
- Controls: play, 0.5×/1×/2×, ±0.1 s step, the sync offset with its source and a ±0.1 s nudge.
- No-video mode (trace and map only) for a lap with no dashcam.
- Mobile stacks the panes.

**Tier 2 adds (F8b, F16):** pins and trace marks coloured found / missed / false alarm; labels ▲ and misses ✕ on the
trace; the live scoreboard; next miss / next false alarm; the event list; the tabs; Hear it; deep links. The full
layout follows.

**Full layout (desktop ≥ 1280 px):** header (drive picker · REAL DRIVE · date and time IST · Bengaluru · vehicle · phone ·
measured Hz); dashcam video (640×360, ±0.1 s sync) beside the map (path, car dot, pins coloured found / missed / false
alarm) beside the scoreboard (TP, FP, FN, P, R, the match rule, n labels, detector version); a full-width uPlot trace
(band-passed jolt, speed, labels ▲, detections ●, misses ✕) on one shared playhead; controls (play, 0.5×/1×/2×, ±0.1 s
step, next miss, next false alarm, sync offset with its source); and an event list. Mobile stacks the panes with the
scoreboard as a sticky footer.

**Behaviour:**
- One playhead follows `video.currentTime + offset`. Clicking the trace or an event seeks the video.
- Counters **count up as the playhead passes each event**; a "final" toggle shows whole-drive totals. Breakers first,
  potholes in a second row tagged "secondary".
- Match rule on screen: "±1.0 s per pass, one-to-one · 20 m after merge".
- Colours: green found, amber false alarm, red missed, grey "manhole/joint (not scored)" and "rumble (not scored)".
- "Next miss / Next false alarm" jump to 3 s before the event.
- **Hear it:** runs the warning engine and clips on the drive's GPS, so a visitor hears the warnings.
- Deep links: `/replay?drive=<id>&t=134`, `/replay?hazard=<id>`.
- Source line: "Real drive, recorded {date time} IST, Bengaluru, {vehicle}, phone on {mount}, measured {hz} Hz. Labels
  by hand from the dashcam (rule: front wheels cross). Test drive, never used for tuning."
- Footer: "`make prove DRIVE=<id>` prints these same numbers", linked to the file.
- Tier 3: a night-frame toggle that darkens the video ("darkened for illustration").

**Tabs [Tier 2, F16]:** Advised speed (scatter, fit, comfort line, tape data, two traces of one breaker at two speeds) ·
Trust (precision and recall vs passes, with the optimism note) · How it was measured (labelling rule, tolerance,
detector version, dev vs test drives, known false-alarm causes, the proof command).

**Data:** a static bundle per drive written by `make prove`: `video.mp4` (H.264, 640×360, < 60 MB, kept out of git),
`trace.json` (25 Hz for display), `detections.json` (straight from the detector), `labels.json`, `path.geojson`,
`meta.json`, `eval.json`. It needs no API, so it works from any static host.

---

## 16. The demo video (target 2:52, hard ceiling 2:58 = the table, never 3:00) and what each beat needs
Criteria key (from the event page): C1 idea and impact · C2 built on AWS · C3 design and usability · C4 execution ·
C5 demo video. About 380 words of voice-over; captions burned in; 1080p; browser zoom 125-150%; seed reset before each
take; no static screen held for 30 s.

**Every beat is filmed with Tier 1 and 1b features.** The "adds if built" column is used only for a Tier 2 feature that
was built and passed its acceptance line; otherwise the Tier 1/1b shot stays as written.

| time | beat | crit. | Tier 1 / 1b shot | needs | adds if Tier 2 is built | if missing |
|---|---|---|---|---|---|---|
| 0:00-0:08 | Hook | C1 | Windscreen in the dark, headlights find an unpainted breaker, the car lurches (filmed at 25 km/h or less). "{filming time}, a December morning in Bengaluru. Still dark." | night drive | — | Replay frame, darkened and labelled |
| 0:08-0:25 | User and gap | C1 | Driver (real with consent, or the persona over the road); MoRTH caption; prior-art names as text. "Waze and Intents Go mark bumps; researchers did it in 2008. None tells you how slow to take *this* one, or publishes its accuracy." | stats re-verified | — | — |
| 0:25-0:35 | Name and promise | C1 C2 C3 | Parked: phone into the mount, one Start tap, pre-flight rows go green. "…merged on AWS." | F1, F10 | — | — |
| 0:35-1:05 | **Flow, real input** (first working screen by 0:40) | C3 C4 | Night. Airplane-mode icon. The ring shrinks, the English clip "Speed breaker in 100 metres. Slow to 15.", digits red → green as the car slows. A second approach. A 2-3 s desk-replay side-by-side: "Night: first call at 100 m · Fog: 150 m at 40 km/h" (no real fog needed; filmed on a grade-1 or grade-2 breaker, §7.2). Caption on the drive footage: "pack built by the same pipeline; AWS rebuild identical (make parity)"; address bar out of frame. | F6, F7, F12 | the second approach in Hindi (F11) | no 1b screen by the shoot: the Tier 1 plain screen, and a second take in the Sat 18:15 slot; no car: desk demo on a phone, labelled REPLAY |
| 1:05-1:25 | How slow, and why | C4 | The Map coloured by severity (yellow / orange / red). One breaker's jolt on the trace on two laps, and its popup: "grade 3 · slow to 10". "The harder it jolts, the slower it says." | F5, F21 | the jolt-vs-speed scatter crossing the comfort line at "{s}" (F5b) | — |
| 1:25-1:45 | Merged drives + failure beat 1 | C4 C3 | One breaker after one drive: dashed pin, chime only; after the second drive: solid pin, spoken. The other direction stays silent in the desk demo. | F4, F6; `push-drives ONLY=<d1>` then `ONLY=<d2>` on AWS (or `rebuild UPTO=` locally, labelled LOCAL) | the trust curve (F16); a false alarm fading (F4b) | — |
| 1:45-1:55 | Failure beat 2 | C3 | An undriven stretch: the grey "No hazard data on this stretch" band and its clip. | F6b | Fastest vs Smoother (F18) | GPS weak (F6b); if both were trimmed, beat 1:25-1:45 carries the failure beat alone; never the opposite-direction silence |
| 1:55-2:20 | **Proof** | C4 C5 | The simple Replay: the breaker under the wheels, the spike on the trace, the pin on the map. Then `make prove` in a terminal: "On laps we never tuned on: precision {P}, recall {R}, over {n} breaker crossings." | F8, F2b | the live counters ticking and a scrub to a miss (F8b); the CRAWDAD insert, captioned "Data: CRAWDAD jiit/accelerometer (IEEE DataPort), CC BY 4.0" (F20) | a Sensor Logger lap in no-video mode |
| 2:20-2:50 | **AWS running** (25-30 s, moving) | C2 C5 | Three CloudFormation stacks CREATE_COMPLETE in ap-south-1 (2 s); a live upload (the M2 one) lands in S3 through API Gateway; its Step Functions execution runs Detect → Merge → Publish and goes green; a CloudWatch log line; a DynamoDB hazard item and its `PASS#` items; the `voice/en-IN/` folder and the manifest's `polly-neural`; CloudFront serving the pack; the `make parity` output (2 s). Shot list in AWS-MIGRATION.md §9. | F22 | the Amazon Location base map, captioned (2 s; if built: optional in Tier 1, else Tier 2); SnapToRoads snapped vs raw (F26); the voice state machine | any piece not live is labelled LOCAL (same code); at least one real-account Step Functions run and one Polly render |
| 2:50-2:58 | Limit + URL | C5 | Laptop landing page with "Watch a real drive". "Tested on {routes} Bengaluru route, one car. The speeds come from a severity table, not a safety limit." | F9 | "…fitted per breaker, not a safety limit" (F5b) | — |

The voice-over says "processed on AWS", not "detected live on AWS": the phone warns locally by design, and AWS computes
everything it says.

---

## 17. Priority and the one cut order
Replaced by **"Build tiers"** at the top of this file. In short: Tier 3 never starts; Tier 2 is cut bottom-up; Tier 1b is
trimmed in the order listed there; Tier 1 is never cut and uses its named fallbacks. The AWS-side order is in
AWS-MIGRATION.md §8.

---

## 18. Risks and fallbacks

### 18.1 The vehicle ladder
**Confirmed on Dec 17: a car with a driver (rung R-A/R-B); the owner arranges the driver and the routes.** The lower
rungs below stay only as fallbacks if that falls through.

| rung | setup | beats that survive | what changes |
|---|---|---|---|
| R-A | a friend's or family car; the friend drives, the builder is the passenger | all | nothing |
| R-B | a hired cab or auto for 1-2 h; the driver agrees to film and to repeat a loop at set speeds | all; speed variety may be thinner | vehicle class `car` or `auto`; consent clip |
| R-C | a two-wheeler with a handlebar mount; a pillion records and films | all except the car-specific framing | class `two-wheeler`, own fit and comfort line, labelled on screen; the rider never touches the phone; precision reported per class |
| R-C' | solo two-wheeler: the owner rides his own two-wheeler with a handlebar-mounted recorder phone and a helmet- or chest-mounted second phone as dashcam; he starts before moving and stops after parking, zero touch; **daytime only, after at least 6 h of sleep** (S1 then runs Fri 09:00-12:00 after sleeping 02:30-08:30, and the later Friday rows shift by 1.5 h) | all except the car-specific framing and the night shot | class `two-wheeler`, labelled; the 0:35 night beat becomes the desk demo labelled REPLAY; the §3.4 speed caps apply |
| R-D | **last resort**, no vehicle in time: a friend records with Sensor Logger (+ dashcam if they have one); CRAWDAD; walking to tape-measure breakers | 0:08, 0:25, 1:25 (friend's passes), 1:55 (friend's drive or CRAWDAD), 2:20 | 0:35 is the desk demo labelled REPLAY; 1:05 uses the shared slope, labelled; the anchor is weaker and the limits say so |

**Devices** (one line in LEARNINGS on Thursday night): phone A records and warns (Sensor Logger in the background during
S1); phone B is the dashcam; the iPad films phone A's screen from the back seat in the hero shoot. The two-device run
(F14) is Tier 3.

### 18.2 On-device tests (raw results in `docs/evidence/`, one pass/fail line each in `docs/LEARNINGS.md`)
**Thursday night (the essentials):** T1 and T4. **Friday 06:00, at L0 on the overnight build:** T9 and T11; then T5 and
T8 in the parked car. **After the service
worker (Tier 1b):** T6. **Only if convenient:** T2 and T10 as one overnight screen-on recording on the charger. **Not
run:** T3 (its retry path is written into the pre-flight copy if a denial ever happens) and T7 (it matters only for the
Tier 3 two-device run).
| id | test | pass | if it fails |
|---|---|---|---|
| T1 | `devicemotion` rate on each phone for 60 s | ≥ 45 Hz | 25-45: breakers only; < 25: Sensor Logger records |
| T2 | sensors and wake lock hold 30 min, screen on, charger in | no gaps | Auto-Lock Never; Sensor Logger |
| T3 | motion permission: deny, then retry | a documented retry works | write the path into the pre-flight copy |
| T4 | GPS in airplane mode: first fix time, accuracy, speed/heading null or negative | fix < 30 s, ≤ 20 m | derive speed and heading from fixes |
| T5 | audio with the silent switch on and off, after 10 min idle, over car Bluetooth | audible in every supported case | force "silent off" in pre-flight; `navigator.audioSession.type = 'playback'` where it exists; WAV beeps |
| T6 | airplane mode, reload, start warnings | a cached clip plays in airplane mode within 2 s | fix the service-worker cache list; check the Web Audio player reads the cached bytes |
| T7 | iPad: cellular model? GPS fix? | yes / yes | a second phone |
| T8 | sync double tap visible in the dashcam audio and the accelerometer | both clear | tap harder; add a hand clap |
| T9 | phone opens the local build over HTTPS and gets motion events | yes | the tunnel or certificate fallback (STACK-LOCAL.md §6) |
| T10 | 45 min screen-on on a charger | no thermal dimming | lower brightness; shorter runs |
| T11 | one Start tap grants motion, audio unlock and wake lock | all three | two taps |

### 18.3 Ranked risks
1. **The confirmed car or driver falls through** → the ladder above.
2. **iOS motion rate** (DAY-1). Breakers survive at 25 Hz (potholes are Tier 2 anyway). Sensor Logger is the
   evaluation recorder if needed.
3. **Replay sync.** If the taps don't line up, the proof looks fake. Tested on D1; manual nudge as fallback.
4. **Advised-speed identifiability** (Tier 2). 3-5 passes may give a flat or noisy slope. Pooled slope, guard, band
   table, and "slow down" when the interval is wide. Tier 1 sidesteps it with the table (§11.7).
5. **Persistent confusers** (manholes, joints) re-fire. Tier 1's count score confirms a spot that fires on two drives;
   Tier 2's re-fire rate f is the fix. Matches to `other` are reported separately in both tiers.
6. **AWS lands late** because the build is local first. The AWS core must be live by Saturday 15:00 for the 2:20 beat.
   First contact is early (the account smoke on Thursday night, the first `cdk deploy` on Friday night (about Sat 00:30)), and PLAN.md
   has the labelled partial fallback.
7. **Clean-pass starvation.** Once warnings work, drivers slow below 12 km/h, so repaired breakers fade only by time.
   Acceptable; listed as a limit.
8. **Small, dependent evaluation set.** One car, one route, 15-30 hazards. Wilson intervals will be wide (24/30 gives
   0.63-0.90). Said on screen.
9. **SnapToRoads quality in Bengaluru** (Tier 2). Tier 1 uses raw GPS and heading, so it can't be hurt by it.
10. **Season fit needs care,** because the tool also works the rest of the year. The honest framing in §2.2 and fog timing as a real behaviour are the
    answer. Real fog is a bonus shot, never required.
11. **On-screen statistics.** MoRTH figures and the airport fog event are re-read at the source before filming.
12. **Breadth.** The tiers fix it: the video needs only Tier 1 and 1b, Tier 2 starts only after Gate 2, and the cut
    order at the top of this file is binding at every gate.

---

## 19. Sources (public)
- Event page and rules: https://www.wemakedevs.org/aws/winter , https://www.wemakedevs.org/aws/rules (read Dec 17)
- Pothole Patrol (Eriksson et al., MobiSys 2008): https://people.cs.rutgers.edu/~badri/553dir/papers/sensor/mobisys08.pdf
- Nericell (Mohan et al., SenSys 2008): https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/Nericell-Sensys2008.pdf ;
  slides: https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/ramjee-nericellkaistmar2009.pdf
- Speed-Breaker Early Warning System (Jain et al., NSDR 2012): https://www.usenix.org/conference/nsdr12/speed-breaker-early-warning-system
- CRAWDAD jiit/accelerometer: https://ieee-dataport.org/open-access/crawdad-jiitaccelerometer
- Intents Go method (2018 write-up): https://electronicsforu.com/resources/cool-stuff-misc/automated-navigation-technology-intent
- Ather Pothole+ rollout: https://www.autocarpro.in/news/ather-energy-begins-rollout-of-pothole-alerts-to-scooter-fleet-133776
- Waze road-feature alerts: https://support.google.com/waze/answer/14964557
- SmartRoadSense speed power law: https://pmc.ncbi.nlm.nih.gov/articles/PMC5336061
- IRC:99-2018 (Tables 3.1, 3.2, p. 21): https://law.resource.org/pub/in/bis/irc/irc.gov.in.099.2018.pdf
- MoRTH Road Accidents in India 2024: https://morth.gov.in (re-read before use)
- Bengaluru airport fog, Dec 10 (§2.2 line 2): https://www.rustourismnews.com/2026/12/11/indigo-warns-passengers-as-dense-fog-disrupts-bengaluru-airport-flights/
  (one outlet; re-read before use, and add a second outlet if one is found)
- Bengaluru sunrise times (§2.2 line 1): https://www.timeanddate.com/sun/india/bangalore (re-read before use)
- Amazon Location data attribution: https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html
- Amazon Polly voices and regions: https://docs.aws.amazon.com/polly/latest/dg/available-voices.html ,
  https://docs.aws.amazon.com/polly/latest/dg/neural-voices.html
- Amazon Location SnapToRoads: https://docs.aws.amazon.com/location/latest/APIReference/API_SnapToRoads.html
- DeviceMotionEvent.interval and requestPermission: https://developer.mozilla.org/en-US/docs/Web/API/DeviceMotionEvent/interval ,
  https://developer.mozilla.org/en-US/docs/Web/API/DeviceMotionEvent/requestPermission_static
- GeolocationCoordinates.speed / heading: https://developer.mozilla.org/en-US/docs/Web/API/GeolocationCoordinates/speed
- WebKit motion permission after a worker round-trip: https://bugs.webkit.org/show_bug.cgi?id=269706
- iOS silent switch and Web Audio: https://bugs.webkit.org/show_bug.cgi?id=237322 ; Audio Session API:
  https://developer.mozilla.org/docs/Web/API/AudioSession/type
- Sensor Logger: https://apps.apple.com/us/app/sensor-logger/id1531582925
