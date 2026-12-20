#!/bin/zsh
# usage: run_replay.sh <outdir>
OUTD=${1:?usage: run_replay.sh <outdir>}; mkdir -p $OUTD
cd /Users/chaitanyakartik/Projects/speedbreaker-ahead/.claude/worktrees/wf_e3a672bf-451-1/web
for D in 01MA718YETNJ2XJTDP5GCSD9MW 01MA4MR9ZJW8WVYA7GN37P348P 01MA703T6NBNW06103XQEK87DT; do
  SBA_DATA_DIR=/Users/chaitanyakartik/Projects/speedbreaker-ahead/.sba-data SBA_REPLAY_DRIVE=$D SBA_REPLAY_OUT=$OUTD/$D.json \
    npx vitest run src/lib/replay.test.ts > $OUTD/$D.log 2>&1
  grep -E "TOTALS|Tests " $OUTD/$D.log
done
