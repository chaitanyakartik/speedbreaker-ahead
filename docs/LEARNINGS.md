# Learnings: one dated line per decision or breakage

- 2026-12-17 23:59 IST: overnight build (W1) started on branch `overnight-1` from `HANDOFF.md`.
- 2026-12-17: ADDED `docs/CONTRACTS.md` to pin shapes SPEC §14 leaves open (chunk header, `.sba.zip` layout, store `members`, deterministic hazard IDs, clip IDs, pack `st`/`provenance`). STACK-LOCAL points at it.
- 2026-12-17: SPEC §7.3 conflict: the test list says a parallel service lane 20 m away stays silent, but the rule's cross-track limit (≤ 25 m) lets it through. Implemented the rule as written; the vector expects `ahead: true` and names the conflict. Owner to decide (tighten cross-track, or accept).
- 2026-12-17: Ports gain `StorageAdapter.exists` and `HazardStore.scan_prefix` (needed by the rebuild to list drives). DynamoDB twin will be a Scan with a begins_with filter (small table, Tier 1).
- 2026-12-17: Makefile does not `include .env` (inline `# comments` would leak trailing spaces into values); Python and Vite read `.env` themselves.
- 2026-12-18: CDK OAC grant on the public bucket is "any CloudFront distribution in this account" (in SbaStateful), not the one SbaWeb distribution: naming it makes a cross-stack cycle and a second bucket policy would overwrite the auto-delete one. AWS-MIGRATION §4 updated.
- 2026-12-18: `make bundle` (arm64, py3.12, numpy 2.2.6 + scipy 1.16.3 wheels for aarch64-manylinux2014) is 163 MB unzipped, under the 250 MB Lambda limit. `make synth-cdk` synthesises all three stacks with no credentials. Not deployed; not invoked.
