# Speed-Breaker Ahead: the plan from Thursday 23:00 to Sunday 23:00 IST

Status: v3, Dec 17, 23:00 IST. Rebuilt around the **build tiers** at the top of `docs/SPEC.md` (the change log is at the
end of `docs/REVIEW.md`). What gets built is in `docs/SPEC.md`; how, in `docs/STACK-LOCAL.md` and
`docs/AWS-MIGRATION.md`. This file is the clock.

Every internal time below is a plan and can move. Only three things are fixed by the event:
- submissions close at **midnight IST, Sunday Dec 20**;
- the form is editable until then;
- **the team roster locks on the first submit**.

**The tiers in one line each:**
- **Tier 1:** the working prototype. Local by Friday night (Gate 1), on AWS by Saturday afternoon (Gate 2).
  **Departure from the Tier 1 date the owner gave ("by Fri night"):** the local Tier 1 chain meets it at Gate 1 (Fri
  22:00), with first AWS contact at Sat 00:30. The AWS half lands Sat 08:00-15:00 because Friday's daylight goes to
  drives and labelling (C21). **Needs the owner's OK.**
- **Tier 1b:** the visual show. App features (F12, F6b, F7b, F8) by Sat 15:00 (Gate 2), with F12 ready by the 04:30
  set-up for the Saturday 05:00 shoot; F23: the architecture diagram by 15:00, the screenshots by Sat 19:30; F24: take 1
  by Sat 23:00, the final cut by Sun 18:00.
- **Tier 2:** only after Gate 2 passes, and only until the Saturday 18:00 freeze.
- **Tier 3:** not this week.

**Who does what.**
- "Owner" is the builder. He runs every drive **from the passenger seat and never drives a recorded or filmed drive**;
  the confirmed driver drives. He also labels, deploys, reviews diffs in fixed slots, and makes the video.
- "Agent" is the coding agent (at most 2 working in parallel). It writes code and tests, and never deploys or spends
  money.
- Work an agent runs while the owner is away (asleep, or out on a drive) has its tests written first, so a review means
  reading test output, not re-deriving the code.
- **Tier order is strict** (the repo's `CLAUDE.md`): no Tier 1b work until the Tier 1 flow runs end to end on the
  laptop (Gate 1 is the formal check on real data); the AWS part of Tier 1 continues alongside Tier 1b and is checked at
  Gate 2; no Tier 2 work before Gate 2 passes.

**Already decided (not revisited):**
- The driver and the car are confirmed; the owner plans the routes.
- Commit trailers are off: the repo's commit-msg hook strips AI co-author lines. The writeup says "Built with Claude
  Code" and lists what it did.
- The roster stays solo. Helpers are thanked in the README and `CONTRIBUTIONS.md`, and never added as team members.

**Internal deadlines:**
| when | what |
|---|---|
| Thu night | the overnight cloud build session runs (`HANDOFF.md`): Tier 1 local, unattended, no AWS |
| Thu 23:45 | **M0:** AWS account smoke done (§1); a support case filed before midnight for anything blocked |
| Fri 06:45 | **L0:** the overnight build's recorder works on phone A over the ngrok origin; Export drive → AirDrop → `make import-drive` → `make process` |
| Fri 07:00-10:30 | **session S1:** dev laps (D1) and test laps (D2-D4), at the time agreed with the driver |
| Fri 16:00 | parameters frozen on D1 |
| **Fri 22:00** | **Gate 1:** the Tier 1 demo path 3× in a row, **locally** |
| Sat 00:30 | first `cdk deploy` of the three stacks (one Lambda imports scipy) |
| Sat 05:00-07:00 | pre-dawn hero shoot (the Tier 1b night screen) |
| **Sat 15:00 at the latest** | **Gate 2:** the Tier 1 path **on AWS** plus Tier 1b, 3× in a row |
| Sat 15:00-18:00 | Tier 2, only if Gate 2 passed |
| **Sat 18:00** | **feature freeze** |
| **Sat 23:00** | **insurance submission** (repo + take-1 video + full writeup) |
| Sun 18:00 | final video uploaded |
| **Sun 23:00** | **hard stop** |

---

## 1. Tonight, essentials only (Thu 23:00 → about 00:30)
The overnight cloud session (`HANDOFF.md`) builds Tier 1 local while the owner sleeps. The owner's own list is short:

1. **Commit and push the docs** (owner, 23:45-23:55, after M0, so the support-case cut-off at midnight is never squeezed).
   The overnight cloud session (W1) clones the repo, so it is launched only after this push, with the new `HANDOFF.md`
   in it (an older clone would build `make prove` on synthetic data). **Needs the owner's OK** (W1 starts about an hour
   later than in v3). The setup commit exists (`.githooks/`, `.gitignore`, `CLAUDE.md`,
   `HANDOFF.md`, `PRIOR-ART-COMPARISON.md`). **Before `git add docs/`, add the missing ignore lines below** (at least
   `docs/_draft-*.md`), or the draft files get committed. The next commit holds:
   - the five design docs in `docs/` (never the `_draft-*` files);
   - `CONTRIBUTIONS.md` ("I decided / AI did / I caught");
   - `submission/answers.md`, with every form field label and length limit copied from the live form, and an "AI tools
     used" block ("Built with Claude Code", and what it did: design docs, code, tests, research). Amazon Polly is listed
     as the product's text-to-speech, not as a coding tool;
   - `.gitleaks.toml` with a rule for the 12-digit account ID (and for Location keys, `v1\.public\.[A-Za-z0-9_-]+`, in
     case Tier 2 adds them);
   - the full `.gitignore` (the setup commit lacks the lines for drafts, `.sba-data/`, `build/`, videos and zips):
     ```
     .env
     .env.*
     !.env.example
     .sba-data/
     build/
     web/dist/
     infra/cdk.out/
     docs/_draft-*.md
     *.mp4
     *.mov
     *.sba.zip
     raw/
     ```
2. **M0 AWS account smoke** (owner, 23:00-23:45, by hand with the AWS CLI; redacted results in `docs/evidence/`):
   1. the paid plan, and the credits visible in Billing → Credits;
   2. a budget with **credits excluded**, alerts at $5 / $15 / $40 by email;
   3. Polly: `aws polly describe-voices --language-code en-IN --engine neural` lists Kajal, and one `synthesize-speech`
      renders one English clip (one more line checks hi-IN, for Tier 2);
   4. `cdk bootstrap aws://<account>/ap-south-1`;
   5. **CloudFront** (do this one first: its account-verification block is the slowest to clear):
      `aws cloudfront create-distribution --origin-domain-name <any-bucket>.s3.ap-south-1.amazonaws.com --profile winterhacks`
      returns a distribution in `InProgress` (then disable it, and delete it once it shows `Deployed`; Friday morning is
      fine). **Step Functions:** create a one-state `Pass` machine (it needs a role trusted by `states.amazonaws.com`,
      with no permissions) and run `start-execution` once; it reaches `SUCCEEDED`; then delete the machine and the role.
      **Lambda:** `aws lambda get-account-settings`, with `ConcurrentExecutions` recorded.

   Bedrock is not needed (no LLM). Location, SnapToRoads, geofences and route queries are not tested tonight (Tier 2/3).
   **Any AccessDenied or verification error: open a support case before midnight, and set up the Amplify fallback
   (AWS-MIGRATION §2) the same night.** Five steps in 45 min is tight: if M0 runs over, the docs commit moves, never
   the support case.
3. **Phone sensor test** (owner, 23:55-00:25, on phone A, before the app exists): **T1** (Safari motion rate, from a
   one-file `devicemotion` test page that shows `event.interval`, written by the main-chat coding agent tonight, about
   15 lines of HTML, served over the ngrok origin) and **T4** (GPS fix time and accuracy in airplane
   mode). T9 and T11 need the real app and run at L0 on Friday 06:00. One pass/fail line each in `docs/LEARNINGS.md`.
4. **Sensor Logger fixture** (owner, 5 min): a real 1-minute Sensor Logger export, recorded away from home or with its GPS
   columns replaced, committed as the importer's test fixture. If the free version limits export (UNVERIFIED), buy Pro.
5. **One line in LEARNINGS:** phone A records and warns; phone B is the dashcam; the iPad films phone A in the hero
   shoot.

**Moved off tonight by the tiering:** the Hindi listener (Tier 2, F11), the CRAWDAD download (Tier 2, F20), the corridor
fetch (Tier 2, F26), the route gate (Tier 2, F18), the Location key and SnapToRoads checks (Tier 2), the iPad GPS check
(only for the Tier 3 two-device run). The vehicle is already confirmed.

---

## 2. Timeline
Agent work packages W1-W8 and their hours are in §4.1.

### Thursday Dec 17
| time | owner | agents | checkpoint |
|---|---|---|---|
| 23:00-23:45 | **M0** (all five steps, CloudFront first) | **W1, the overnight cloud session** (`HANDOFF.md`), launched only once the docs commit (with the new `HANDOFF.md`) is pushed, about 23:55, because the session clones the repo: skeleton, recorder PWA (with the debug overlay), detector level 0/1, local API + store + Tier 1 merge, minimal warning view, `make prove-sim` on synthetic fixtures (SIMULATED; `make prove` refuses them), then `cdk synth` only. Unattended, no AWS credentials, tests written first, pushed hourly | M0 results (redacted) in `docs/evidence/` |
| 23:45-00:30 | 23:45-23:55 docs commit; 23:55-00:25 T1 and T4 (§1 item 3); Sensor Logger fixture; device line in LEARNINGS | (W1) | K1, K8 |
| 00:30-06:00 | sleep | (W1 continues; it ends by writing `MORNING.md`) | `MORNING.md` pushed |

### Friday Dec 18
| time | owner | agents | checkpoint |
|---|---|---|---|
| 06:00-07:00 | read `MORNING.md`; **L0** on the overnight build: T9 and T11, a 2-min recording exported, imported and processed; mount, dashcam, cables; **T5** (audio) and **T8** (sync taps) in the parked car; **write the dev/test split into LEARNINGS:** D1 (dev) = the first 2 laps each way, D2-D4 (test) = every later lap. If L0 fails: Sensor Logger records S1 (decided now, no debate) | **W2** A: finish whatever W1 left of the detector. B: whatever W1 left of import and capture (the Sensor Logger importer only if L0 failed); sync cross-correlation and the minimal label page (`/label`) | **L0** (K10, K11); split in LEARNINGS |
| 07:00-10:30 | **Session S1** (SPEC §13.1): about 10-minute laps, each lap its own drive; sync taps at every Start and Stop; Sensor Logger alongside; spoken 1/2/3 ratings; demo breakers crossed at about 15 / 25 / 30 km/h within the SPEC §3.4 caps | (W2) | every lap exported |
| 10:30-11:00 | travel; `make import-drive` for every lap; draw `data/route/route_polygon.geojson` around the loop (5 min; `freeze-fixture` refuses to run without it) | | all laps on the laptop; route polygon committed |
| 11:00-12:00 | **review slot**; **sync check on D1** (K2) | **W3** A: merge (clustering, passes, count trust, severity table, rebuild incl. `rebuild UPTO=`), pack, `freeze-fixture` (crops to the route polygon). B: matching + metrics (the scorer tuning needs, done by 14:00); `clips-polly` script + manifest | D1 sync offset |
| 12:00-14:00 | label D1 blind in the minimal label page (detections hidden) | (W3) | D1 labels committed |
| 14:00-16:00 | **review slot**; `make clips-polly` (53 English clips; if Polly was blocked at M0, the `say` pack, labelled); tune DEFAULTs on D1 only, scored by W3's matching + metrics (detector thresholds, grade cut points against the spoken ratings), then **`make freeze-params`**; hash into LEARNINGS. **Only now are the test laps opened.** | (W3) | **frozen params committed;** a clip pack on disk; a rebuild over D1 publishes a pack with the demo breakers Confirmed |
| 16:00-19:00 | **re-drive reserve**, used only if D1 showed a capture bug (new test laps, same rules). Otherwise: label the test laps D2-D4 blind | **W4** A: Tier 1 warning engine (ahead, timing, Web Audio clip player, plain screen; `tools/gen_audio.py` and the chime); desk demo + laptop landing (both in by about 19:45); then the `make prove` wrapper with the regression gate. B: Map page; F10 safety lock, Home, safety card (both needed by Gate 1); then CDK, all of it (the three stacks with the Detect → Merge → Publish → Finish chain, and `make bundle`), ready for the Sat 00:30 deploy. If W4 runs late, the CDK slips into W5 first | labels progressing |
| 19:00-22:00 | **review slot**; finish labelling D2-D4; `make preview` on the phone; a parked check (about 20:00, once the warning engine and desk demo are in): Start, network off, the desk demo speaks | (W4) | warning plays on the phone with no network |
| **22:00** | **Gate 1** (§5) | — | pass → Tier 1b and AWS work continue; fail → no Tier 1b work; agents fix Tier 1 until it passes; CDK work continues |
| 22:00-01:00 | **video script** (~380 words against SPEC §16, read against a stopwatch); **about 00:30: first `cdk deploy`** of the three stacks; invoke the Lambda once; result in LEARNINGS (phones stay on ngrok); **about 00:45: a first look at the night screen** on phone A over `make preview` against the 04:30 go/no-go lines, failures written down (the `answers.md` draft and the README skeleton moved to Sat 15:00-18:00) | **W5** A: Tier 1b fog/night screen (ring, digits, beeps, Night and Fog modes), done by about 00:00. B: AWS adapters (S3, DynamoDB), the Lambda shim, the upload routes; `tools/outputs_to_env.py` + `tools/smoke_aws.py` (any CDK left over from W4 comes first) | stacks `CREATE_COMPLETE`; `import scipy.signal` works in Lambda |
| 01:00-04:30 | sleep | overnight agent, tests and docs only | — |

### Saturday Dec 19
| time | owner | agents | checkpoint |
|---|---|---|---|
| 04:30-07:00 | set-up from 04:30; **04:30-04:45 go/no-go:** on phone A over `make preview`, the desk demo at 40 km/h on a grade-1 or grade-2 breaker fires at 100 m in Night and 150 m in Fog, the ring shrinks, and beeps play only above advised + 3 km/h (the F12 acceptance line); any fail → the plain Tier 1 screen for the shoot. **Pre-dawn hero shoot 05:00-07:00** (session D5): the Tier 1b night screen, English Polly clips, airplane mode on, the opposite-direction silence; about 2 test laps. The phone is on the ngrok origin with a laptop-built pack: **address bar out of frame**, and the shot is captioned (§7) | **W6** A: service worker (offline reload); start the simple Replay. B: phone uploader + My drives; `push-drives` (incl. `ONLY=<drive_id>`), `parity`, `web-deploy`, `publish-static`, `voice-aws` | footage on disk |
| 07:00-08:00 | travel, breakfast; read W6 test output | (W6) | — |
| 08:00-09:30 | **M1:** `cdk deploy` with the Tier 1 functions; switch the phone to CloudFront under the origin rule; a live 2-min upload (a **rehearsal**; the ingest shot is filmed at M2) | **W7** A: finish the simple Replay + bundles (by 10:00), then video export + blur (by 11:00, so M3's `publish-static` ships blurred video); then README v1 + architecture diagram. B: deploy fixes; GPS-weak and no-data states with the coverage list; seed + `reset-demo` | M1 checkpoint (AWS-MIGRATION §7) |
| 09:30-11:00 | **M2:** every upload runs Step Functions. Push the first demo drive alone (`make push-drives ONLY=<d1>`), film the Map (dashed) + desk demo (chime); push the second (`ONLY=<d2>`), film solid + spoken; then `make push-drives` for the rest (one at a time, in order; d1 = the first lap over the demo breaker in the filmed direction, d2 = the next lap in that direction; any lap before or between them (opposite direction) is pushed with `ONLY=` in `started_at` order, so `make parity` replays the same order); `make parity`; **film a second live 1-min upload with the CloudFront URL in frame** (the video's ingest shot; its execution is the one filmed for AWS-MIGRATION §9 item 4); label D5 | (W7) | M2 checkpoint; parity equal |
| 11:00-12:00 | **M3:** `make voice-aws` and `make publish-static ENV=aws` (clips, pack and Replay bundles on CloudFront); airplane-mode check on CloudFront; **a parked warning shot with the CloudFront URL in frame** (before airplane mode goes on) | (W7) | M3 checkpoint; Replay loads signed out, blur checked on every frame (if the Replay isn't ready at 11:00: the M3a/M3b split in AWS-MIGRATION §7, and the outsider test moves to 13:00) |
| 12:00-13:00 | **outsider test:** someone who hasn't heard the pitch opens the deployed URL on a laptop; watch without helping | (W7) | result in LEARNINGS (and the writeup) |
| 13:00-15:00 | fix the first place the outsider got stuck; README screenshots; run Gate 2 | fixes | — |
| **≤ 15:00** | **Gate 2** (§5). Run it as soon as M3 is green; it may pass before 15:00 | — | pass → Tier 2; fail → AWS cut order (AWS-MIGRATION §8), then the labelled LOCAL fallback |
| 15:00-18:00 | **the named owner buffer for a late Gate 2;** Tier 2 uses only what is left. `submission/answers.md` draft; README skeleton; fresh `git clone` into a scratch folder, run the README steps exactly as written; `make secrets-scan`; `make reset-demo` on AWS (from the laptop, owner profile). **For each Tier 2 item that lands: the re-freeze chain (§5), about 1 h** | **W8: Tier 2 in SPEC order:** F5b, F4b, F8b, F16, F18, F11 … Each item ends with its acceptance line, or it is not merged | clone test passes |
| **18:00** | **feature freeze** | stop writing features | tag `freeze` |
| 18:00-19:30 | AWS console shots (AWS-MIGRATION §9); screen recordings of the Replay, Map and desk demo; 5+ README screenshots. 18:15-19:00: a second night take only if the pre-dawn footage failed (or used the plain Tier 1 screen) | README v2 from `results/prove/report.md` | shots on disk |
| 19:30-22:30 | **video take 1** from Friday's script: voice-over in the owner's own voice, cut, captions burned in, 1080p, upload **unlisted**, open signed out on a phone. A rough cut is accepted; Sunday's re-cut is the real one | — | link works signed out |
| 22:30-23:00 | set the repo public; **insurance submission**: repo URL + take-1 URL + the full writeup from `answers.md`, every field filled | — | **submitted; roster locked** |

If the Tier 1b night screen is not ready by 04:30 (not ready = fails the 04:30-04:45 go/no-go check), the shoot uses the
Tier 1 plain screen, and the 18:15 slot films a second night take with the 1b screen. If Gate 1 slipped past Saturday
00:00, the night screen was never started: the same rule applies.

### Sunday Dec 20
| time | owner | checkpoint |
|---|---|---|
| 08:00-14:00 | re-cut (about 3 h); README polish; optional Builder Center blog | — |
| by 18:00 | **final cut uploaded** (HD processing lags), checked signed out on a phone, pasted with "Save changes". **Never withdraw**: it deletes the answers. | final link in the form |
| 18:00-22:00 | pre-submit checklist (§6); final edits | done by 22:00 |
| **23:00** | **hard stop** | — |

---

## 3. Kill checks (each has a pass line and a pre-decided action)
| id | check | when | pass | if it fails |
|---|---|---|---|---|
| K1 | motion rate on phone A (T1) | Fri 00:25 (§1, Thursday night) | ≥ 45 Hz | 25-45 Hz: the 25 Hz profile (breakers only, which is all Tier 1 needs); < 25 Hz: Sensor Logger records every evaluation drive, and its importer is built at once |
| K2 | sync taps visible in the dashcam audio and the accelerometer on D1 | Fri 11:00 | peak ≥ 3× the next | hand clap at the dashcam; manual offset with the nudge slider, value recorded |
| K3 | AWS account (M0, §1) | Thu 23:45 | every M0 call returns | support case before midnight; the blocked piece stays LOCAL and is labelled. Polly blocked: the `say` pack, labelled; Gate 1 never waits on it |
| K8 | GPS in airplane mode (T4) | Fri 00:25 (§1, Thursday night) | fix < 30 s, ≤ 20 m | speed and heading derived from fixes; pre-flight waits for a fix |
| K10 | ngrok origin on the phone (T9) | Fri 06:45 (L0) | motion events over HTTPS; the app loads (not the warning page); Export → import works; ngrok usage far under the quota | mkcert + LAN origin (STACK-LOCAL §6), or Sensor Logger for S1 |
| K11 | one-tap start (T11) | Fri 06:45 (L0) | motion + audio + wake lock in one tap | two taps |
| K13 | detector recall target (≥ 0.80 per pass) on the test laps | Fri 22:00 (Gate 1) | met | report the miss as measured (**targets never move**); the small model is Tier 3 |

**Moved by the tiering:** K4 vehicle (confirmed); K5 route gate (Tier 2, F18, run only before F18 is built); K6 echo and
K7 pitch (Tier 2); K9 iPad GPS (only for the Tier 3 two-device run); K12 power-law guard (Tier 2, F5b: checked before a
fitted pack replaces the table); K14 Hindi sign-off (Tier 2, F11); K15 CRAWDAD (Tier 2, F20).

---

## 4. Hours ledger (is the plan feasible?)

### 4.1 Agent hours, cumulative by checkpoint
Capacity per window = wall-clock hours × 2 agents. W1 is the unattended overnight cloud session (`HANDOFF.md`); it is
counted at the 7 agent-hours the v2 plan gave this window, although it runs most of the night with several sub-agents.
Whatever it finishes beyond the W1 row (it is briefed to go on to the detector, merge, warning view and `make prove-sim`)
comes off W2-W4 and becomes extra slack; the ledger does not rely on it. The Friday-night overnight agent writes tests
only and is not counted. Estimates for
pieces that did not change keep their v2 values; the savings come from scope moved to Tier 2 and 3 (the corridor, the
fit, log-odds trust, Replay counters and tabs, Hindi, the voice state machine, Location, the full Hazard page, tape).

| window | Tier 1 work (agent-hours) | Tier 1b work | need | capacity | cumulative need / capacity → checkpoint | slack at checkpoint |
|---|---|---|---|---|---|---|
| W1 Thu night → Fri 06:00 (overnight cloud session) | skeleton, config, three ports, local adapters, runner, API (3.0); recorder, pre-flight, IndexedDB, Export drive (2.5); debug overlay (0.5) | — | 6.0 | 7 (counted) | 6.0 / 7 → **L0** (Fri 06:45) | 14.3% |
| W2 Fri 06:00-11:00 | detector level 0/1 (4.0); `import-drive` (0.5); sync + minimal label page (2.5); Sensor Logger importer (1.0) **only if L0 failed** | — | 7.0 (8.0 if L0 failed) | 10 | 13.0 / 17 → D1 processable and labellable | 23.5% (17.6% if L0 failed) |
| W3 Fri 11:00-16:00 | merge: clustering (1.0), passes + count trust + rebuild incl. `UPTO=` (2.0), severity table (0.5); pack (0.5); `freeze-fixture` with the route-polygon crop (0.5); matching + metrics (1.5, done by 14:00); `clips-polly` + manifest (1.0) | — | 7.0 | 10 | 20.0 / 27 → **freeze**, pack with Confirmed breakers | 25.9% |
| W4 Fri 16:00-22:00 | warning engine, Tier 1 (2.5); `gen_audio.py` + chime (0.25); desk demo + landing (1.0); `make prove` wrapper + regression gate (1.0); Map page (1.5); F10 lock + Home + safety card (1.0); CDK three stacks + `make bundle`, all of it (2.5) | — | 9.75 | 12 | 29.75 / 39 → **Gate 1** | 23.7% (21.2% if L0 failed) |
| W5 Fri 22:00-01:00 | AWS adapters + Lambda shim + upload routes (2.0); `outputs_to_env.py` + `smoke_aws.py` (0.5) | fog/night screen (2.0) | 4.5 | 6 | 34.25 / 45 → first deploy | 23.9% |
| W6 Sat 05:00-08:00 | uploader + My drives (1.5); `push-drives` (incl. `ONLY=`), `parity`, `web-deploy`, `publish-static`, `voice-aws` (1.5) | service worker (1.0); simple Replay, first part (1.5) | 5.5 | 6 | 39.75 / 51 → **M1 ready** | 22.1% |
| W7 Sat 08:00-15:00 | deploy and outsider fixes (3.0) | simple Replay, rest + replay bundles (2.0, by 10:00); video export + blur (1.0, by 11:00); README v1 + architecture diagram (1.0); GPS-weak + no-data states + coverage list (1.0); seed + `reset-demo` (0.5) | 8.5 | 14 | 48.25 / 65 → **Gate 2** | 25.8% |
| W8 Sat 15:00-18:00 | — (Tier 2 only, after Gate 2) | — | — | 6 | Tier 2 in SPEC order | — |

**Totals:** Tier 1 = 38.25 agent-hours (27.25 local + 11.0 AWS); Tier 1b = 10.0; together 48.25 (49.25 if L0 failed and
the Sensor Logger importer is built in W2). The v3 ledger (48.0) lacked rows for the debug overlay, `gen_audio.py` + the
chime, and `outputs_to_env.py` + `smoke_aws.py`; they are now counted.

**What this decides:**
- **Gate 1 (Fri 22:00): 29.75 of 39 agent-hours used, 23.7% slack, under the 25% bar.** The work Gate 1 itself needs
  (Tier 1 local) is 27.25 of 39, 30.1% slack. The difference is the CDK (2.5), which rides in W4 because it removes risk
  for the Sat 00:30 deploy; if W4 runs late, the CDK slips into W5 (4.5 of 6) before anything Gate 1 needs slips.
  **Needs the owner's OK.**
- **Intermediate checkpoints:** D1 processable 23.5%, freeze 25.9%, first deploy 23.9%, M1 ready 22.1%. W5, the window
  that builds the night screen for the 05:00 shoot, now runs at 4.5 of 6 instead of 6 of 6.
- **Gate 2 (Sat 15:00): 48.25 of 65 used, 25.8% slack** (16.75 agent-hours). v2 needed about 62 to the same gate.
- **The slack is never pre-spent on Tier 2.** It absorbs slips first. The optional extras paid from it: the Amazon
  Location base map (0.5), only once Tier 1 is otherwise done; and the PMTiles extract (`tools/pmtiles_extract.sh`,
  about 1.0), only if the OSM tile-policy check fails before the deploy.
- **Tier 2 gets W8 (6 agent-hours), plus any time Gate 2 frees by passing early.** Rough sizes, in build order: F5b
  2.0, F4b 1.0, F8b 1.5, F16 1.5, F18 2.0, F11 0.5 (+ a native listener), F3 2.0, F17 1.5, F25 1.5, F26 2.0, F20 2.0.
  In practice the first three or four fit.
- If Gate 1 slips past Saturday 00:00, the fog/night screen is not started; the 05:00 shoot uses the Tier 1 plain
  screen and the Sat 18:15 slot films the 1b take (§2 note under Saturday). The AWS adapters move to W6 and M1 to Sat
  09:30.

### 4.2 Owner hours (Thu 23:00 → Sun 23:00 = 72 h)
| item | hours |
|---|---|
| sleep (Fri 00:30-06:00 5.5 + Sat 01:00-04:30 3.5 + Sat 23:00-Sun 08:00 9) | 18 |
| drives: S1 (3.5), pre-dawn D5 (2), travel (1) | 6.5 |
| labelling ~16 laps blind (D1 4, D2-D4 about 10, D5 2) at ~20 min each | 5.5 |
| M0 (0.75), phone tests tonight and at L0 (1), first deploy (0.5), M1-M3 (3.5) | 5.75 |
| diff review (three fixed Friday slots, plus reading test output) | 6 |
| outsider test + fixes | 1 |
| README, writeup, CONTRIBUTIONS, LEARNINGS | 3 |
| docs commit, Sensor Logger fixture, device line | 0.5 |
| AWS console shots, screen recordings, the CloudFront parked shot | 2.5 |
| video: script Friday night (1.5) + take 1 voice-over, cut and upload (3) + Sunday re-cut (3) | 7.5 |
| re-drive reserve (conditional, Fri 16:00-19:00) | 3 |
| Tier 2 re-freeze chains (conditional, Sat 15:00-18:00) | ≤ 3 |
| meals | 4.5 |
| unallocated (breaks, things breaking) | ~5.25 |
| **total** | **72** |

The Sat 15:00-18:00 window is the named owner buffer for a late Gate 2; Tier 2 uses only what is left. The
`answers.md` draft and the README skeleton moved there from Friday night, which frees about 1 h for the night-screen
look at 00:45 and keeps Fri 06:00 → Sat 15:00 from being fully allocated.

**Friday is still the long day** (06:00 to 01:00). Tape measuring (1.5 h) left the owner's day with F13.

---

## 5. Gates in detail
**Gate 1 (Fri 22:00, local, Tier 1).** Three runs in a row, no fixes between them:
1. import one real lap and `make process` it;
2. the pack is published;
3. `make preview` on the phone, Start, network off;
4. the desk demo plays the English warning at the right band (Polly clips if K3 passed, else the labelled `say` pack,
   checked by the `engine` field in the clip manifest), and the opposite direction stays silent;
5. the Map shows the breakers coloured by grade;
6. `make prove` prints per-pass breaker precision and recall for the test laps.

**Fail:** no Tier 1b work until it passes. The CDK work continues; it removes risk and adds no feature.

**Gate 2 (by Sat 15:00, AWS + Tier 1b).** Three runs in a row:
1. a drive enters through API Gateway and S3;
2. the Step Functions execution (Detect → Merge → Publish) goes green;
3. the pack is on CloudFront;
4. the phone, on the CloudFront origin and in airplane mode, warns with the Polly clips on the night/fog screen;
5. the Replay loads from CloudFront signed out, with the same numbers as `make prove DRIVE=<id>`;
6. F6b and F7b pass their acceptance lines, or are recorded as trimmed in SPEC order.

An item replaced by its AWS-MIGRATION §8 fallback (the live phone upload → `make push-drives`) counts as passed if the
video labels it as such.

**Fail:** the AWS cut order (AWS-MIGRATION §8), then the labelled partial fallback: the video still shows a real Step
Functions run and a real Polly render. **Tier 2 does not start.**

**Never cut (any gate):**
- Tier 1, using its fallbacks;
- the night/fog screen with Fog timing;
- the Replay's video and trace, served from CloudFront;
- the desk demo;
- the safety rules (F10);
- AWS on camera (ingest, Step Functions, Lambda, DynamoDB, a Polly render, CloudFront);
- the README, `submission/answers.md` and the video.

**Tier 2 re-freeze chain** (after any Tier 2 item that changes the pack or the numbers, about 1 owner-hour, in the
Saturday 15:00-18:00 slot):
1. `make freeze-params` (new hash in LEARNINGS, the change listed as made after the freeze);
2. `make prove` and update `data/expected.json`;
3. `make bundle && cdk deploy SbaCompute`;
4. `make push-drives` and `make parity`;
5. `make publish-static ENV=aws`, so the Replay on CloudFront never goes stale against `make prove`.

---

## 6. Pre-submit checklist (Sat 22:30, and again Sun 22:00)
- [ ] Repo public; history continuous since Dec 17; no squashes, no rewrites, no project work dated before Dec 17,
      08:00 IST.
- [ ] `make secrets-scan` clean on tree and history, including the custom account-ID rule. `docs/evidence/` holds only
      redacted JSON.
- [ ] README in the STACK-LOCAL §1 order: one line + screenshot; user and moment; **90-second judge route** (CloudFront
      URL, Replay link, both opened signed out); 5+ real screenshots that load; architecture diagram; Where AWS fits;
      proof command with real output; data sources and what is simulated; **Built, not in the video / not built**; run
      it yourself; Credits mirroring `THIRD_PARTY.md`; **AI tools used (Built with Claude Code) and what the owner
      decided**.
- [ ] `submission/answers.md`: every form field; the five criteria as headings with one proof each; the problem, the
      build, where AWS fits; the **"AI tools used" block** ("Built with Claude Code", and what it did).
- [ ] **Every feature named in `answers.md` appears in the video.** Everything else sits under "Built, not in the video"
      in the README, never in the writeup.
- [ ] `THIRD_PARTY.md` credits and licences; the map attribution is visible ("© OpenStreetMap contributors"; the Amazon
      Location data providers too if that style was built).
- [ ] Video under 3:00, public or unlisted, opens signed out on a phone; captions burned in; AWS visibly doing work.
- [ ] Every claim in the video and README points at code or a run; every REPLAY, SIMULATED, seeded and LOCAL item is
      labelled.
- [ ] Consent recorded for everyone whose face, voice, drive or dashcam footage is published; the plate and face blur
      checked on every published frame (Replay, YouTube video, README screenshots).
- [ ] Roster still solo; helpers thanked in the README and `CONTRIBUTIONS.md`.
- [ ] Deployed URL works signed out; `make reset-demo` left a seeded, finished state; the Replay loads.
- [ ] Statistics on screen re-read at their sources (SPEC §2.2).
- [ ] Budget alert email tested; Billing checked today.

---

## 7. Video production notes
- The script of about 380 words against SPEC §16 is written and stopwatched on Friday night. Saturday's take 1 is
  voice-over, cut and upload only.
- **Every shot is a Tier 1 or 1b feature.** A Tier 2 feature enters the cut only if it was built and passed its
  acceptance line (SPEC §16, "adds if built" column).
- First working screen by 0:40. No static screen for 30 s. One number from our own run on screen.
- Before each take: `make reset-demo`, browser zoom 125-150%, notifications off, a 10 s mic test.
- Label every REPLAY, SIMULATED, seeded and LOCAL shot on screen. **Any drive shot filmed before M1 (Sat 08:00) that
  shows a URL is labelled LOCAL.** The pre-dawn hero shot ran on the local origin, so its caption reads "pack built by
  the same pipeline; AWS rebuild identical (make parity)", and the AWS beat shows the parity output.
- The CloudFront URL appears on camera in the M2 live-upload shot (Sat 09:30-11:00; the M1 upload is a rehearsal) and
  in the parked warning shot at M3 (Sat 11:00-12:00).
- Archive the final video, screenshots and one replay drive with the repo (videos as a release asset, not in git).
