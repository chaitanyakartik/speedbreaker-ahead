#!/usr/bin/env bash
# Build the PWA (into build/amplify-dist, or $SBA_WEB_OUT) and deploy it to AWS Amplify Hosting (manual zip deploy, no Git connection).
# Used instead of the SbaWeb CloudFront stack while the account is not verified for CloudFront (2026-12-18, LEARNINGS).
# Amplify rewrites come from infra/amplify-rules.json (versioned; applied on every deploy): /v1, /packs and /voice ->
# the HTTP API (reverse proxy, same origin for the PWA), then every other route -> /index.html (the SPA rule stays LAST).
#   AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 SBA_AMPLIFY_APP=<appId> [SBA_API_URL=https://...] bash tools/amplify_deploy.sh [--no-build]
set -euo pipefail
: "${AWS_PROFILE:?set AWS_PROFILE=winterhacks}"; : "${AWS_REGION:?set AWS_REGION=ap-south-1}"
[ "$AWS_PROFILE" = winterhacks ] && [ "$AWS_REGION" = ap-south-1 ] || { echo "refusing: only winterhacks/ap-south-1"; exit 1; }
APP="${SBA_AMPLIFY_APP:?set SBA_AMPLIFY_APP to the Amplify app id}"
BRANCH="${SBA_AMPLIFY_BRANCH:-main}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Build into a separate folder by default: web/dist is served live by the local preview (:44028, LEARNINGS 2026-12-18).
OUT="${SBA_WEB_OUT:-$ROOT/build/amplify-dist}"
# The Amazon Location key ships in the bundle (public by design, restricted to tiles): fetched here, never committed.
if [ "${1:-}" != "--no-build" ]; then
  VITE_LOCATION_KEY="$(aws location describe-key --key-name sba-maps --query Key --output text)" \
  VITE_LOCATION_REGION=ap-south-1 bash -c 'cd "$0/web" && npx tsc --noEmit && npx vite build --outDir "$1" --emptyOutDir' "$ROOT" "$OUT"
fi
API="${SBA_API_URL:-https://drpy5mphi9.execute-api.ap-south-1.amazonaws.com}"
RULES="$(sed "s#__API__#${API%/}#g" "$ROOT/infra/amplify-rules.json")"
aws amplify update-app --app-id "$APP" --custom-rules "$RULES" >/dev/null
echo "amplify rewrites set: /v1 /packs /voice -> $API, SPA last"
ZIP="$(mktemp -d)/dist.zip"
(cd "$OUT" && zip -qr "$ZIP" .)
read -r JOB URL < <(aws amplify create-deployment --app-id "$APP" --branch-name "$BRANCH" --query '[jobId,zipUploadUrl]' --output text)
curl -sf -X PUT -H 'Content-Type: application/zip' --upload-file "$ZIP" "$URL" >/dev/null
aws amplify start-deployment --app-id "$APP" --branch-name "$BRANCH" --job-id "$JOB" >/dev/null
for _ in $(seq 1 60); do
  S=$(aws amplify get-job --app-id "$APP" --branch-name "$BRANCH" --job-id "$JOB" --query job.summary.status --output text)
  case "$S" in SUCCEED) echo "deployed job $JOB: https://$BRANCH.$(aws amplify get-app --app-id "$APP" --query app.defaultDomain --output text)"; exit 0;;
    FAILED|CANCELLED) echo "deploy $S (job $JOB)"; exit 1;; esac
  sleep 5
done
echo "timed out waiting for job $JOB"; exit 1
