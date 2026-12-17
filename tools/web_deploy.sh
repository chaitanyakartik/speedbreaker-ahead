#!/usr/bin/env bash
# `make web-deploy` (AWS-MIGRATION §3.5, §6). THE OWNER RUNS THIS, after `make web-build`:
#   AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 bash tools/web_deploy.sh [--dry-run]
# Syncs web/dist to s3://<public bucket>/app/ with --delete SCOPED TO app/ (packs, clips and replays are untouched),
# then invalidates /index.html and /sw.js on the CloudFront distribution. Names come from .env.aws
# (tools/outputs_to_env.py). --dry-run prints the commands and calls nothing.
set -euo pipefail

DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

if [ "${AWS_PROFILE:-}" != "winterhacks" ] || [ "${AWS_REGION:-}" != "ap-south-1" ]; then
  echo "refusing: web_deploy needs AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 (CLAUDE.md)" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_AWS="${SBA_ENV_AWS:-$ROOT/.env.aws}"
DIST="${SBA_WEB_DIST:-$ROOT/web/dist}"
[ -f "$ENV_AWS" ] || { echo "no $ENV_AWS: run tools/outputs_to_env.py > .env.aws after the deploy" >&2; exit 2; }
val() { grep -E "^$1=" "$ENV_AWS" | tail -1 | cut -d= -f2- | sed -e 's/[[:space:]]*#.*$//' -e 's/[[:space:]]*$//'; }
BUCKET="$(val SBA_BUCKET_PUBLIC)"
DOMAIN="$(val SBA_CLOUDFRONT_DOMAIN)"
[ -n "$BUCKET" ] && [ -n "$DOMAIN" ] || { echo "SBA_BUCKET_PUBLIC / SBA_CLOUDFRONT_DOMAIN missing in $ENV_AWS" >&2; exit 2; }
[[ "$BUCKET" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] || { echo "SBA_BUCKET_PUBLIC is not a bucket name: '$BUCKET'" >&2; exit 2; }
[ -f "$DIST/index.html" ] || { echo "no $DIST/index.html: run make web-build ENV=aws first" >&2; exit 2; }

P=(--profile winterhacks --region ap-south-1)
SYNC=(aws s3 sync "$DIST/" "s3://$BUCKET/app/" --delete "${P[@]}")
FIND=(aws cloudfront list-distributions --profile winterhacks
      --query "DistributionList.Items[?DomainName=='$DOMAIN'].Id | [0]" --output text)

if [ "$DRY" = 1 ]; then
  echo "${SYNC[*]}"
  echo "${FIND[*]}"
  echo "aws cloudfront create-invalidation --profile winterhacks --distribution-id <id of $DOMAIN> --paths /index.html /sw.js"
  exit 0
fi

"${SYNC[@]}"
DIST_ID="$("${FIND[@]}")"
if [ -z "$DIST_ID" ] || [ "$DIST_ID" = "None" ]; then
  echo "no CloudFront distribution with domain $DOMAIN" >&2
  exit 1
fi
aws cloudfront create-invalidation --profile winterhacks --distribution-id "$DIST_ID" --paths /index.html /sw.js
