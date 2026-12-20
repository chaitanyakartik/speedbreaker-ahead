# Contributions: who decided, who built, what was caught

## The owner decided
- The product, the tiers, the spec, the plan and the AWS design (docs/, written with Claude in design sessions).
- Local first, then AWS; serverless only; no LLM in the product.

## Claude Code did (overnight build, Dec 17-18, unattended cloud session)
Built the Tier 1 local prototype from `HANDOFF.md`, working on branch `overnight-1`. An integrating session wrote the
skeleton, the shared contracts (`docs/CONTRACTS.md`), the Polly clip script and the CDK app. It then ran four parallel
sub-agents in separate git worktrees and merged their branches without squashing:
- the detector, SIMULATED generator and prove tools;
- the store, merge, trust, API and importers;
- the recorder PWA;
- the warner, map and desk demo.

Every decision the docs did not cover is a dated line in `docs/LEARNINGS.md`. The state and open questions are in
`MORNING.md`.

## Caught and fixed (overnight)
- `make` exported its own default `SBA_DATA_DIR` over the caller's environment, so a test run wrote into the repo's
  `.sba-data/`. Fixed with `?=`.
- Agent worktrees were briefly committed as gitlinks. A follow-up commit removed them and ignores `.claude/worktrees/`.
  No history was rewritten.
- The CDK bucket policy for CloudFront OAC would have conflicted with the auto-delete policy. The grant moved into
  `SbaStateful`.
- gitleaks flagged a localStorage key name as an API key. That one string is allowlisted.
- The detector's literal hit-length and rumble rules misclassified smooth humps in SIMULATED runs. They were changed and
  flagged for the owner to accept or revert; the params were never touched.

## Second overnight session (Dec 18, early hours, after the owner went to bed)
- **Asked of Claude:** "a few hours of crunching".
- **Built:** sync, the blind `/label` page, `freeze-fixture` and `freeze-params`; the phone uploader; generated sounds
  and the macOS voice fallback; the AWS adapters and the owner-run AWS scripts (moto only, no AWS calls); `make tune`.
- **How:** worktree sub-agents, merged without squashing.
- **Two independent read-only reviews** reproduced bugs on SIMULATED data before any fix. The integrator fixed:
  - clock mapping across iOS page suspensions;
  - the noise background after a pull-away;
  - the label time axis;
  - five deploy blockers (Step Functions state passing, IAM, the smoke function, pack float types, run
    reconciliation).

  Each fix has a regression test and a LEARNINGS line.
- **Third review and soak test:** a third read-only review and a 13-minute browser soak of the real recorder code found
  four more problems:
  - rebuild ignoring new params;
  - Finalise data loss;
  - silent audio after an iOS suspend;
  - held positions in the privacy zones.

  All four are fixed, with regression tests.

- 2026-12-18, before the first real drive: the owner asked for a flat-road calibration step (10-20 s) and a live feed of bumps, potholes and severity while recording. Claude built both on the recorder screen as additive code (the stored drive format and the offline detector are unchanged), with unit tests and a browser test, and logged the design in LEARNINGS.

- 2026-12-18, evening: the owner asked for one simple shared username/password login, a way to filter past drives, and a way to tell his own recordings from a teammate's by the phone used. Claude built the backend for it (login with signed tokens, a drives list filtered by phone and stage, a drive-detail view, packs served through the API for the Amplify host) on both the laptop server and the AWS Lambda. While doing it Claude found that the deployed API role's SSM permission had no parameter name, so it matched nothing; it is fixed in the CDK code and a test now checks it.

- 2026-12-18, night: integration of the login, past drives and themes. The owner had asked for one shared login, filtering past drives by phone and stage, and telling his drives from a teammate's by phone. Claude wired the three builders' work into the app (login gate, themed home with stage entries and past-drive filters, a /live map stage, the survey screen redesign from the drafts, a drive detail map, a themed warn screen with crash detection) and wrote an end-to-end test that runs the whole flow in all three themes. Caught during the work: the live preview server on :44028 serves `web/dist`, so a test build there changed what the owner's server showed; it was rebuilt from the last commit and tests now build elsewhere.

- 2026-12-19, early morning: a correctness review and a design review of the night's work, then fixes. Caught and fixed: a speed breaker followed by a normal stop could start the crash countdown; a long Live map drive could exceed DynamoDB's 400 KB item limit and never upload; the upload status poll re-read every raw chunk; a failed SSM read returned 500; the privacy trim missed live-event positions; Amplify had no /packs or /voice rewrite and the map key accepted any amplifyapp.com site. Design: this phone's drives are marked with an accent bar and teammates' with a colour dot per phone, the phone is named from Home, offline-detector marks look different from live ones, survey labels fit, a "No GPS" readout, readable errors. The AWS deploy of this work is left for the owner to run (MORNING-2.md).

- 2026-12-19, afternoon: the live (phone) breaker rule caught 1 of 6 main-road breakers that the offline detector caught on the new car drive. Claude traced it step by step on the raw drive (results/live-fix-2026-12-19/DIAGNOSIS.md): the live hf_frac had no 20 Hz top edge, unlike offline. Claude made the live detector compute hf_frac with the offline band at the end of each event, without changing any threshold, and measured it on all three drives (RESULTS.md: 6/6, with 3 new no-tap pops at spots the offline rule also flags).

- 2026-12-19, evening: the owner asked for two views: a polished one to show people (login user123 / user123) and the
  admin one as it is, plus a map of the speed breakers themselves. Claude added roles to the login (server-checked; the
  drives API is admin-only), a simple user Home with three cards and the Look picker, and a Road map page of every mapped
  breaker (confirmed vs possible, tap for details). Caught on the way: the uploader would have marked every user-login
  drive as failed when the admin-only status poll answered 403; it now counts as uploaded, with a test.
- 2026-12-19, evening: the owner asked for a navigation use case: pick a source and a destination and show the best road by quality, with simulated data allowed. Claude built POST /v1/route (Amazon Location routes on AWS, a simulated offline provider on the laptop), scoring by the real mapped speed breakers and a clearly labelled SIMULATED road-quality field, and a themed /navigate page with route cards, plus tests. The AWS piece (IAM grant, SBA_ROUTES=aws) is in the CDK code; deploying it is left to the owner.
- 2026-12-19, evening: a review of Navigate caught that a road nobody had driven showed "0 speed breakers" and could be picked as the best road, that breakers were called real even when a pack is simulated, that billed routing had no cost cap, and that the offline fake gave synthetic routes a faster speed. Claude fixed all four: per-route drive coverage ("68% of this road driven" / "Not driven yet"), undriven roads ranked on time and simulated quality only, provenance-aware wording, a response cache and a 60-per-hour limit (429), and one speed model in the fake; plus brighter alternate route lines on the vivid look.
- 2026-12-20: the owner asked for a small ML model (it need not be perfect) and a metrics page. Claude fixed a protocol first (results/ml-2026-12-20/PROTOCOL.md), fitted a logistic regression with leave-one-drive-out scoring from the calibration's own code, and reported that it does worse than the rule (3/10 main-road breakers found vs 9/10); the map keeps the rule and the model only adds a probability to each detection. Added GET /v1/metrics and a /metrics page (km, drives, breakers mapped, pipeline runs, rule vs ML table) for both logins, with tests.
