# Overnight build brief (Thu Dec 17 night → Fri Dec 18 morning)

You are building **Speed-Breaker Ahead** overnight, unattended, in a cloud session. The owner reviews your work Friday
morning, then goes on the first real drive at about 07:00–10:00. Your job is to have the **Tier 1 prototype built, tested
and runnable locally** by then, so the first drive captures usable data and the detector runs on it the same morning.

## SCHEDULE CHANGE (owner, Fri Dec 18 ~00:30 IST) — read before anything else
The owner is unavailable until **Fri Dec 18, 17:00 IST**. You have the whole night AND Friday daytime, unattended.
- **First task:** update `docs/PLAN.md` to this new shape, with a short note at the top, and commit it:
  - now → Fri 17:00: this cloud session builds;
  - Fri 17:00 → night: the owner + a local session deploy to AWS (budgets, `cdk deploy`, hosting, Polly clips) and finish;
  - **Sat Dec 19: testing only** (real drives, labelling, detector tuning, video, insurance submit by 23:00);
  - Sun: polish, final video, submit before 23:00.
- **Your scope through Fri 17:00** (strict order; each item green before the next):
  1. Items 1–7 below (Tier 1 local, end to end, `make prove-sim`, `cdk synth`).
  2. Then Tier 1b that needs no AWS and no real drive:
     - the fog/night warning screen (ring, big advised speed, beeps);
     - the Replay page, wired to synthetic fixtures and labelled SIMULATED until real laps exist;
     - the full CDK code for AWS Tier 1 (synth only, never deploy);
     - the `make clips-polly` script (written, not run: there are no AWS credentials here);
     - README draft in the agreed order.
  3. Then a `make demo-local` that runs the whole flow on the laptop in one command, plus a written checklist for the owner's 17:00 session (exact commands for AWS login check, budgets, deploy, clips, hosting).
- Keep the hourly pushes. Update `MORNING.md` (rename the heading "Status for the owner") every ~3 hours, so the owner can check progress on GitHub from the phone.

## Start
1. Run the "First command" from `CLAUDE.md` (hooks path + git identity).
2. Read `CLAUDE.md`, then `docs/SPEC.md` (Build tiers first), `docs/PLAN.md` and `docs/STACK-LOCAL.md`.
3. Work on a branch `overnight-1`. Commit at every working state. Push the branch at least every hour, so nothing is lost
   if the session is reclaimed.

## Scope tonight (in this order, finishing each before the next)
1. **Skeleton.** The repo structure from STACK-LOCAL §2, Makefile, `.env.example`, `.gitignore`, a gitleaks config, and the
   README skeleton in the order from STACK-LOCAL §1 ("Our own bar").
2. **Phone recorder (PWA).**
   - DeviceMotion + Geolocation capture, with the iOS permission tap and a wake lock.
   - A visible sample-rate readout (`event.interval`), and the debug overlay (`/debug` + corner pill, STACK-LOCAL §3.1).
   - Export a trip file in the documented raw-trip schema.
   - Also an importer for Sensor Logger CSV/JSON exports, the backup path.
3. **Detector (Python package).** Tier 1 only:
   - resample, filter, candidate windows
   - rule/threshold speed-breaker detection
   - severity grade
   - the Tier-1 severity→speed table

   Unit tests on **synthetic traces**. Write a small generator for car-crossing-a-breaker signals at different speeds, with
   noise, braking and turns as negatives. Label every synthetic result as synthetic; never present it as real accuracy.
4. **Local API + hazard store + merge.** The adapters from STACK-LOCAL, local implementations only:
   - upload a trip
   - detect
   - store hazards
   - the Tier-1 merge (pass count + time decay)
   - the pack endpoint (`GET /v1/hazards` + the published pack); the ahead test runs on the phone (`ahead.ts`)
5. **Warning view (minimal Tier 1).** It must work offline from a cached hazard list:
   - a map (MapLibre + OSM tiles) with breakers coloured by severity
   - an approach warning using placeholder voice tonight (browser speech synthesis is fine); the English clips are
     rendered from the laptop with `make clips-polly` on Friday
6. **`make prove-sim`.** One command, no network, no AWS; runs the detector on synthetic fixtures and prints
   precision/recall labelled SIMULATED into `results/prove-sim/`. `make prove` exists but refuses any drive with
   `simulated: true`; with no real labelled drive it prints "no labelled real test drives yet", writes nothing and exits 0. Never write `results/prove/` or
   `data/expected.json` from synthetic data; Friday's labelled laps create them.
7. **If all of that is green:** the AWS CDK app in `infra/` per AWS-MIGRATION Tier 1, **`cdk synth` only. Never deploy.**
   Then stop at `cdk synth`; Tier 1b waits for Gate 1.

## How to go fast
Fan out by component in parallel: recorder PWA, detector, API/store/merge, warning view, eval/prove, infra.
- Use subagents in separate git worktrees, sharing the contracts (schemas, API JSON) defined first in step 1.
- Integrate on `overnight-1` after each component's tests pass.
- Don't let two agents edit the same files.

## Hard rules
- **No AWS calls of any kind**, and no secrets. This session has no AWS credentials and needs none.
- **No invented numbers.** Synthetic results are labelled synthetic.
- **No history rewrites, and no AI attribution lines in commits.** The hook strips them anyway.
- **Docs are the source of truth.** If you must deviate, update the doc in the same commit and add a line to
  `docs/LEARNINGS.md`.
- **Stop rule.** If something blocks for more than 45 minutes, write it down and move to the next item.

## Before you stop, write `MORNING.md` at the repo root
- What's done and how to run it:
  - the exact commands to start the local API + PWA
  - how to open it on the phone over HTTPS
- What's not done, and blockers.
- What the owner must do before the 07:00 drive: the phone sensor test steps, the mount, and how to export or upload a drive.
- Commit and push it.
