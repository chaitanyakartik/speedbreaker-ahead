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
