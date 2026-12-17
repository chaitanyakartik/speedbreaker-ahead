# Speed-Breaker Ahead: how to work in this repo

This is a WeMakeDevs × AWS Winter Hacks entry. Building runs Dec 17–20 2026, and submissions close **Sun Dec 20, midnight IST**.

A phone in a car detects speed breakers from its motion sensors and GPS. Many drives are merged into one map of breakers, and
the app warns drivers ahead at night or in fog.

## First command in any new clone or session (cloud included)
```
git config core.hooksPath .githooks && git config user.name "Chaitanya Kartik" && git config user.email chaitanyakartikm@gmail.com
```
The hook strips AI attribution lines from commit messages. Do not add `Co-Authored-By`, `Claude-Session` or
"Generated with" lines to commits or PRs in this repo.

## Read first, in this order
1. `docs/SPEC.md`. Start with **Build tiers**: Tier 1 is the working prototype, Tier 1b the visual show, Tier 2 if there's
   time, Tier 3 after the hackathon.
2. `docs/PLAN.md`: the schedule and gates.
3. `docs/STACK-LOCAL.md`: the repo layout, components, adapters, API and make targets.
4. `docs/AWS-MIGRATION.md`: only when moving a piece to AWS.

The docs are the source of truth. If code has to differ, update the doc in the same commit.

## Rules
- **Tier order is strict.** Finish Tier 1 end to end before any Tier 1b work, and Tier 1b before Tier 2. One flow that runs
  beats five that almost do.
- **Local first.** Everything has to run on the laptop with no AWS account, behind the adapters in STACK-LOCAL. AWS is a
  swap of adapters, not a rewrite.
- **Commits.**
  - Commit at every working state, with small messages.
  - Never squash, rebase or rewrite history; the event's DQ rule is history matching the event dates.
  - The git identity is set per repo. Don't change it.
  - The `commit-msg` hook strips AI attribution lines. AI use is disclosed in the writeup ("Built with Claude Code") and in
    `CONTRIBUTIONS.md`, not in commits.
- **AWS.**
  - Only ever use `AWS_PROFILE=winterhacks AWS_REGION=ap-south-1`. Never the default profile or any other.
  - Never deploy, create paid resources or run destructive AWS commands unless the owner asked in this session.
  - Serverless only: no NAT gateway, ALB, EC2 or RDS.
- **No secrets in the repo.** Use `.env` (gitignored) and `.env.example`. Scan before every push (`gitleaks` or equivalent),
  including git history.
- **Never invent numbers.** No statistics, accuracy figures, model IDs or real-world numbers unless they came from a run or a
  cited source. Every README or video claim must point at code or a run.
- **Third-party code and data** need a credit and a licence note in the README: OSM attribution, CRAWDAD CC BY, and any
  library or snippet.
- **Proof.** `make prove` must stay green. It runs with no network and no AWS.
- **Logging as you go.**
  - `docs/LEARNINGS.md` gets one dated line per decision or breakage.
  - `CONTRIBUTIONS.md` records what the owner decided, what Claude did, and what was caught or fixed.
- **No push to GitHub** unless the owner asked. The repo is private until submission.
