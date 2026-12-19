# Speed-Breaker Ahead: AWS migration plan

Status: v3, Dec 17, 23:00 IST: tagged by **build tier** (SPEC.md, "Build tiers"). Read `docs/STACK-LOCAL.md` first: this
file assumes its ports (§5), pipeline definition (§3.3), storage layout (§4) and API contracts (§7). It says how each
local piece moves to AWS, in what order, with what checkpoint, and what the video must show. UNVERIFIED marks a fact not
checked at the source.

**The goal: AWS does the core job, visibly. Tier 1 on AWS is:**
- **Ingest:** API Gateway issues upload URLs; the phone puts 60 s chunks straight into S3.
- **Processing:** a Step Functions state machine runs Detect → Merge → Publish, each a Lambda, writing hazards and
  passes to DynamoDB and the pack to S3.
- **Voice:** the English clips are rendered with Amazon Polly (from the laptop, `make clips-polly`) and served from S3.
- **Delivery:** CloudFront (in front of a private S3 bucket) serves the app, the hazard pack, the clips and the Replay,
  and proxies `/v1` to the API.

**Optional in Tier 1, otherwise Tier 2:** the Amazon Location base map. **Tier 2:** SnapToRoads, the voice state machine,
route queries. **Tier 3:** geofences.

The phone's live warning stays on the phone **by design**, so it works in airplane mode. AWS computes everything the
phone says. The video says "processed on AWS", never "detected live on AWS".

**Ownership rule.** The coding agent writes the CDK and the scripts. **The owner runs every `cdk deploy`, `cdk destroy`
and any paid command**, always with `AWS_PROFILE=winterhacks AWS_REGION=ap-south-1` (the repo's `CLAUDE.md`).
`make deploy` only prints the command.

**Order.** Local first (the Tier 1 flow works end to end on the laptop by the Friday 22:00 Gate 1), then AWS, one port at
a time. At every step the system still runs end to end, with the remaining ports local. **First contact with AWS is
earlier than the product migration:** the account smoke (M0) runs by hand on Thursday night, and the three stacks are
first deployed on Friday night, about Saturday 00:30 (§7). Saturday's M1 then adds the real functions to stacks that
already work.

---

> **2026-12-18 deviation:** CloudFront is blocked on this new account until AWS Support verifies it, so the PWA is
> served by **AWS Amplify Hosting** (`tools/amplify_deploy.sh`, `/v1/<*>` reverse-proxied to the HTTP API) and the map
> uses **Amazon Location Service Maps v2** via the `SbaMaps` API-key stack. SbaWeb stays in the code for when CloudFront
> is allowed. See LEARNINGS 2026-12-18. Packs (and voice) have no CloudFront either: the API serves them at
> `/v1/packs/<*>` (`/v1/voice/<*>`) from the public bucket, and Amplify needs a `/packs/<*>` → `<api>/v1/packs/<*>`
> rewrite (200) placed before the SPA rule (CONTRACTS §14). The rules live in `infra/amplify-rules.json` (/v1, /packs,
> /voice, then the SPA rule last) and `tools/amplify_deploy.sh` applies them (`aws amplify update-app --custom-rules`) on
> every deploy, so they are versioned. The Location key's referers are only `https://main.d1ffa2n9l81sv7.amplifyapp.com/*`
> plus ngrok/localhost (infra/stacks/maps_stack.py), not every amplifyapp.com site.
> `amplify_deploy.sh` builds into `build/amplify-dist` (override with `SBA_WEB_OUT`), never `web/dist`, which the local
> preview serves. **Deploy order:** SSM `/sba/login` + `/sba/auth-secret` (created 2026-12-19), then `cdk deploy SbaCompute`
> (login routes + the SSM ARN fix), then the Amplify rules, then the web: the new web gates every page on `/v1/auth/login`.

## 1. Region: ap-south-1 (Mumbai) for everything
| need | in ap-south-1? | evidence |
|---|---|---|
| Amazon Location Maps, Places, Routes (incl. SnapToRoads, CalculateRoutes), Geofences (all Tier 2/3, or optional) | yes | https://docs.aws.amazon.com/general/latest/gr/location.html (VERIFIED) |
| Polly neural engine | yes | https://docs.aws.amazon.com/polly/latest/dg/neural-voices.html (VERIFIED) |
| A neural voice for both hi-IN and en-IN | **Kajal** (bilingual) | https://docs.aws.amazon.com/polly/latest/dg/available-voices.html (VERIFIED) |
| Polly generative voices | **not** in Mumbai; Singapore has them | https://docs.aws.amazon.com/polly/latest/dg/generative-voices.html (VERIFIED) |
| Lambda (arm64, python3.12), Step Functions, DynamoDB, S3, API Gateway HTTP API, CloudWatch, SSM | yes (core services; not re-checked one by one) | — |
| CloudFront, Budgets | global | — |

**Decision:** one region, ap-south-1: closest to Bengaluru, one data story, everything we need is there. Optional: render
the clip pack with a generative voice from ap-southeast-1 (`SBA_POLLY_REGION`), only if neural Hindi sounds poor by ear.
It is a build-time render, so the cross-region call is harmless. M0 (Thursday night) checks the account actually lists
Kajal neural for en-IN (and for hi-IN, for Tier 2).

---

## 2. Local → AWS mapping
| port / concern | local | AWS | its job on screen | tier |
|---|---|---|---|---|
| Static web (app, packs, clips, Replay) | the built app (`make preview`) via the ngrok tunnel | **S3 (private) + CloudFront (Origin Access Control)**, one domain that also proxies `/v1`. Named fallback if CloudFront blocks: Amplify Hosting with a manual zip deploy (then the API needs CORS for the Amplify domain) | the URL in the phone's address bar; the Replay page | 1 |
| API | FastAPI over `routes.py` | **API Gateway HTTP API → one `api` Lambda** (`lambda_http.py`) | route list; the ingest log line | 1 |
| Storage | disk + passcode-guarded `/v1/_blob` PUT | **S3**: `sba-raw-<acct>` (private, presigned PUT) and `sba-public-<acct>` (CloudFront origin) | chunk objects appearing under `raw/<drive_id>/` | 1 |
| Hazard store | SQLite single table | **DynamoDB** table `sba`, on-demand, same pk/sk strings; TTL on RUN items | a hazard item with its score, passes and advised speed | 1 |
| Workflow | in-process runner | **Step Functions Standard**, a hand-written chain in `compute_stack.py` (Tier 1: Detect → Merge → Publish → Finish, Catch → MarkFailed); a test asserts its Task names equal `pipeline/definition.py` `STEPS` | **the green graph** | 1 |
| Detection, merge, publish | in-process functions | **Lambda** (arm64, python3.12), one function per step, same `sba` code | "detect drive=… candidates=17 rate_hz=58.9" | 1 |
| Voice | `make clips-polly` from the laptop (Polly, owner's profile); `say` only as a fallback | the same files uploaded to the public bucket by `make voice-aws`. **Tier 2:** a **voice state machine** (Map over the clips) renders them on AWS | the `voice/en-IN/` folder; the manifest's `polly-neural` | 1 (state machine 2) |
| Base map | MapLibre + OSM raster tiles | the same OSM tiles. **Optional / Tier 2:** an **Amazon Location Maps v2** style via an API key (maps only, referer-restricted), falling back to OSM; AttributionControl always on | the map itself (captioned "Base map: Amazon Location Service" only if that style is used) | 1 (Location optional / 2) |
| Map matcher | none in Tier 1 (raw GPS + heading); corridor nearest-edge in Tier 2 | **Location SnapToRoads** (≤ 200 points per call) then the corridor nearest-edge step | snapped vs raw trace | 2 |
| Geofence | haversine | **Location geofence collection** `sba-hazards` + `ForecastGeofenceEvents` | console circles; "140 m, ENTER in 9 s", opposite heading empty | 3 |
| Routes (Navigate, `POST /v1/route`, CONTRACTS §15) | `SBA_ROUTES` unset: SIMULATED local provider (a recorded drive's path + synthetic arcs, no network) | **Amazon Location Routes v2** `geo-routes:CalculateRoutes` (Car, `MaxAlternatives=2`, `LegGeometryFormat=Simple`) from the `api` Lambda (`SBA_ROUTES=aws`, IAM below); no API key. Road quality on the cards stays SIMULATED (`sba/sim/road_quality.py`, kept in the bundle) | the /navigate route cards | built 2026-12-19 |
| Logs and metrics | jsonl + stdout | **CloudWatch Logs** (7-day retention) + Embedded Metric Format | one log line | 1 |
| Write passcode | `.env` | **SSM Parameter Store** SecureString | — | 1 |
| Cost guard | — | **AWS Budgets** with credits excluded | — | 1 |

**Not used, and why** (for the writeup):
- **Bedrock:** no LLM is needed; plain code decides everything.
- **Kinesis / IoT Core:** a handful of drives, batched over HTTPS.
- **AppSync:** real-time push is out of scope.
- **SageMaker:** the rule detector, with no evidence a learned one would gain anything in four days.
- **Cognito:** a passcode guards writes; browser maps need no AWS credentials (OSM tiles, or a Location API key).
- **EventBridge Scheduler:** decay is computed at read time, so no nightly job is needed.
- (Tier 3) Location API keys **cannot** authorise geofencing (they cover maps, places and routes only; VERIFIED,
  https://docs.aws.amazon.com/location/latest/developerguide/using-apikeys.html), so geofence calls go through Lambda.

---

## 3. CDK layout (`infra/`, Python CDK) [Tier 1; Tier 2/3 additions marked]
```
infra/
├── app.py                    env = ap-south-1; budget email from SBA_BUDGET_EMAIL (gitignored .env.aws) or
│                             `cdk deploy -c budgetEmail=…`; cdk.context.json holds no personal fields
├── cdk.json
└── stacks/
    ├── stateful_stack.py     SbaStateful: raw bucket, public bucket, DynamoDB table, budgets
    │                         (+ Location API key, maps only, expires 2027-02-28 [optional/T2]; geofence collection [T3])
    ├── compute_stack.py      SbaCompute: Lambdas (api, detect, merge, publish, finish, mark_failed), the pipeline state
    │                         machine written by hand (4 Tasks + MarkFailed), HTTP API, log groups
    │                         (+ voice Lambdas and the voice state machine [T2])
    └── web_stack.py          SbaWeb: CloudFront distribution (OAC to the public bucket), cache policies, SPA rewrite function
```
Three stacks, so stateful data survives a broken compute deploy, and the video shows three `CREATE_COMPLETE` stacks.

### 3.1 Pipeline state machine (the same step list the laptop runs, written out by hand)
**Tier 1:**
```
Detect → Merge → Publish → Finish
Catch (States.ALL) on every Task → MarkFailed (writes the drive status + error) → Fail
Retry on Lambda.TooManyRequestsException / ServiceException: 3 attempts, backoff rate 2
```
**Tier 2** (when `merge` is split, STACK-LOCAL §3.3):
```
Detect → Snap → Match → Fit → Trust (Map over $.touched ∪ $.refit, MaxConcurrency 4) → Publish → Finish
```
Tier 3 adds `GeofenceSync` before `Finish`.
- The chain is hand-written in `compute_stack.py` (no generator). One pytest asserts its Task names equal
  `sba.pipeline.definition.STEPS`, so the two can't drift.
- (Tier 2) **Snap always runs once added;** `SBA_MATCHER` picks corridor or location. If the Location call fails, the
  step falls back to the corridor nearest-edge on raw GPS and flags `snap_failed`, so `seg_id` is always present.
- **No lock.** One pipeline execution runs at a time: `make push-drives` waits for each execution to finish before the
  next, and `complete` answers `409` while another run is RUNNING. The rebuild stays canonical, so a race that slips
  through is repaired by it. Stated as a limit.
- Every state passes only `{drive_id, run_id, keys…, counts, touched: [hazard ids]}` (Tier 2 adds `refit`); never sample
  arrays. `merge` returns `touched` (≤ about 4 KB). (The 256 KiB state payload limit is UNVERIFIED; a 100-hazard list is
  about 4 KB.)
- **Standard**, not Express: the execution history and graph are in the console with no extra logging setup, and an
  execution name can't be reused (UNVERIFIED, from memory), which makes `complete` idempotent (name =
  `<drive_id>-a<attempt>`; the API also checks the drive's status first, so correctness doesn't rest on this alone).

### 3.2 Voice [Tier 1: laptop render + upload; Tier 2: the voice state machine]
**Tier 1:** `make clips-polly` (STACK-LOCAL §3.3) renders the 53 English clips with Polly from the laptop, and
`make voice-aws` copies `voice/en-IN/*.mp3` and `voice/manifest.json` to the public bucket (keys are deterministic, so a
re-render overwrites in place).

**Tier 2, the voice state machine:** `VoiceSpec` (builds the clip list from SPEC §7.6) → `Synth` (Map, MaxConcurrency 5:
`polly.synthesize_speech`, then `put_object` to `voice/<lang>/<clip_id>.mp3` in the public bucket) → `WriteManifest`
(`voice/manifest.json` with `file`, `mime`, durations and hashes per clip). A Lambda does the synthesis rather than the
direct `StartSpeechSynthesisTask` integration, because that names its output files by task ID.

### 3.3 Lambda packaging (no Docker)
- `make bundle` (includes `sba/params/`, so Lambda runs the frozen parameters): `uv pip install --python-platform aarch64-manylinux2014 --python-version 3.12 --target build/lambda
  numpy scipy`, then copies `sba/` without `api/local_server.py`, without the eval tools and without
  `sim/synth_drive.py` (`sim/road_quality.py` stays: `POST /v1/route` samples the SIMULATED quality field; 2026-12-19). (Tier 2: it also copies
  `data/roads/corridor.geojson` into the bundle at `sba/data/corridor.geojson`, and a unit test asserts it is there.)
- **The zip is first invoked on Friday night** (the first deploy, §7): its handler runs `import scipy.signal`. If that
  fails, rebuild with `--python-platform aarch64-manylinux_2_28` (the python3.12 runtime is Amazon Linux 2023, glibc
  2.34; UNVERIFIED) before falling back to a container image.
- One zip shared by all functions, each with its own handler in `sba/lambdas.py`. boto3 comes from the runtime (pinned
  locally to the runtime's version for tests).
- `make bundle` prints the unzipped size; the limit is 250 MB (VERIFIED,
  https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html). If numpy + scipy ever exceed it, a container
  image is the fallback (UNVERIFIED until the first bundle).
- Memory: 1024 MB for `detect` (filters over a 20-minute drive), 512 MB for `merge` and `publish`, 256 MB for `api`. New
  accounts have reduced memory and concurrency quotas (same page), so nothing larger is requested.

### 3.4 Upload path (designed around limits)
- A 20-minute drive at 60 Hz is about 72k samples × 11 channels: several MB of JSON.
- Lambda's synchronous payload limit is 6 MB (VERIFIED); the HTTP API limit is about 10 MB (UNVERIFIED).
- So 60 s chunks go **phone → S3 by presigned PUT** (~80 KB each, estimate) and never through Lambda. The API only
  issues URLs and starts runs.
- The raw bucket's CORS rule allows `PUT` with `Content-Type` from the CloudFront domain (and the ngrok domain while
  both origins are in use).

### 3.5 CloudFront behaviours (one domain, so `VITE_API_BASE=/v1` is same-origin)
| path | origin | cache | notes |
|---|---|---|---|
| `/v1/*` | HTTP API | disabled; forward all viewer headers except Host | all methods |
| `/packs/*`, `/voice/*`, `/replay/*` (and `/tiles/*` in Tier 2) | public bucket root | `latest.json` and `manifest.json` 60 s; the rest long | no SPA rewrite |
| default `/*` | public bucket, origin path `/app` | hashed assets immutable; `index.html`, `sw.js`, `manifest.webmanifest` no-cache | a CloudFront Function rewrites non-file paths to `/index.html` |

`make web-deploy` syncs `web/dist` to `s3://<public>/app/` with `--delete` **scoped to `app/`** (it can't touch packs,
clips or replays), then invalidates `/index.html` and `/sw.js`.

---

## 4. IAM: one shared pipeline role, a separate `api` role
Kept simple on purpose: per-function roles with `dynamodb:LeadingKeys` conditions cost hours and add ways for the first
deploy to fail. The pipeline steps share one role built with CDK grants.

| principal | allowed | scope |
|---|---|---|
| **pipeline role** (detect, merge, publish, finish, mark_failed; Tier 2 adds snap, match, fit, trust) | `table.grant_read_write_data`; `raw_bucket.grant_read_write`; `public_bucket.grant_read_write` (packs); Tier 2: `geo-routes:SnapToRoads`; Tier 3: `geo:BatchPutGeofence, BatchDeleteGeofence, ListGeofences` | table; both buckets; (route provider; collection) |
| `api` | `s3:PutObject` (to presign) | `raw/*` in the raw bucket |
| | `s3:ListBucket` with prefix `raw/*`, `derived/*` (the 409 missing-chunks check; a missing derived file is then 404, not 403) | raw bucket |
| | `s3:GetObject` `raw/*`, `derived/*` (drive detail: track.json, detections.json, raw chunks before processing) | raw bucket |
| | `s3:GetObject` + `s3:ListBucket` on `packs/*`, `voice/*` (`GET /v1/packs/…` for hosts without CloudFront) | public bucket |
| | `ssm:GetParameter` (+ `kms:Decrypt` via SSM) | `/sba/write-passcode`, `/sba/login`, `/sba/auth-secret` (by full parameter ARN; see LEARNINGS 2026-12-18 on the ARN fix) |
| | `dynamodb:GetItem, Query, PutItem, UpdateItem` (incl. reading `EVAL#latest`) | table |
| | `states:StartExecution` | pipeline state machine |
| | `geo-routes:CalculateRoutes` (Navigate, **in compute_stack.py since 2026-12-19**; UNVERIFIED until deployed) | `arn:aws:geo-routes:<region>::provider/default` |
| | `geo:ForecastGeofenceEvents` (Tier 3) | collection |
| | no delete rights: `POST /v1/admin/reset-demo` exists only locally; on AWS, `make reset-demo` runs on the laptop with the owner's profile | — |
| `voice_synth` (Tier 2) | `polly:SynthesizeSpeech` (resource `*`; the action has no per-voice ARN); `s3:PutObject` `voice/*` | public bucket |
| `write_manifest` (Tier 2) | `s3:ListBucket` (prefix `voice/*`), `s3:PutObject` `voice/manifest.json` | public bucket |
| pipeline / voice state machine roles | `lambda:InvokeFunction` on their own functions; log delivery | — |
| CloudFront | OAC `s3:GetObject`, granted in `SbaStateful` to any distribution of this account (`AWS:SourceArn` = `distribution/*`): naming the `SbaWeb` distribution would make a cross-stack cycle, and a second bucket policy in `SbaWeb` would overwrite the auto-delete one | public bucket |
| browser (optional / Tier 2) | Location API key: `geo-maps:*` on the default provider | allowed referers: the CloudFront domain (+ ngrok while testing); **expires 2027-02-28** (results are unannounced; the README's "Run it yourself" says how to rotate it) |
| `make rebuild` / `make process` / `make push-drives` / `make reset-demo` / `make publish-static` / `make clips-polly` / `make voice-aws` | run on the laptop with the owner's profile `winterhacks` (admin operations; `clips-polly` needs `polly:SynthesizeSpeech`) | — |

- Both buckets keep Block Public Access on.
- The passcode is never in the repo, env files or the web bundle; it is read once per cold start.
- Exact IAM action strings for Location (`geo:…`, `geo-routes:…`, Tier 2/3) are UNVERIFIED until they are first deployed.

---

## 5. Cost controls
- **Budgets** in `SbaStateful` with `CostTypes.IncludeCredit: false` (the default includes credits, which keeps alerts
  silent while credits pay; VERIFIED,
  https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/aws-properties-budgets-budget-costtypes.html). Actual-cost
  alerts at $5 / $8 / $10 by email (a $10/month budget, owner 2026-12-18; the account is on the AWS Free plan, $100 credit); test that one arrives. Budgets refresh slowly (8-12 h reported, UNVERIFIED), so the
  owner also opens Billing → Bills (all Regions) once a day.
- **Serverless only:** no NAT gateway, VPC, EC2, ALB or RDS. DynamoDB on-demand.
- **Throttles:** HTTP API default stage at 10 requests/s, burst 20. Writes need the passcode. Lambda reserved concurrency
  is **not** set by default: new accounts have reduced concurrency, and reserving can fail against the unreserved minimum.
  Check `aws lambda get-account-settings` first (UNVERIFIED per account).
- **Logs:** 7-day retention on every log group; Step Functions log level ERROR.
- **Location** (Tier 2 only): the phone never calls Location per GPS fix. SnapToRoads runs once per drive (a 20-minute drive at 1 Hz is
  about 1,200 fixes = 6 calls of ≤ 200). The map is loaded by people looking at the Map page. Per-request prices were
  not fetched (UNVERIFIED): read them before Tier 2 uses Location and record them in `docs/evidence/`.
  Navigate (`POST /v1/route`): at most one CalculateRoutes request per "Find roads" tap, login-gated, under the same
  stage throttle; nothing calls it in the background. Cost cap in the api Lambda (CONTRACTS §15; design limits, in
  memory per warm instance): answers cached 10 min per from/to rounded to ~50 m, and 60 calls per hour per login token
  (per client IP when the passcode is used) → `429 rate_limited`. Worst case is therefore 60 billed calls per hour per
  token per warm instance. Its per-request price is likewise not fetched (UNVERIFIED).
- **Polly:** 53 English clips × about 45 characters ≈ 2.4k characters per render (126 clips ≈ 5.7k in Tier 2); rendered
  only by `make clips-polly`.
- **CloudFront:** default domain (no certificate, no Route 53).
- **S3:** abort incomplete multipart uploads after 1 day.
- **Target:** ≤ $1/day idle.
- **Teardown after results:** archive the Replay video to a repo release, then `cdk destroy SbaWeb SbaCompute
  SbaStateful` (buckets use auto-delete), and check Bills by Region the next morning.

---

## 6. Commands (the owner runs anything that deploys or costs money)
Every AWS command uses `AWS_PROFILE=winterhacks AWS_REGION=ap-south-1` (exported in the shell, or `--profile winterhacks`).
```
# once
npm i -g aws-cdk             # the cdk CLI
make setup
cdk bootstrap aws://<account>/ap-south-1 --profile winterhacks
aws ssm put-parameter --name /sba/write-passcode --type SecureString --value '<passcode>' --profile winterhacks
aws ssm put-parameter --name /sba/login --type SecureString --profile winterhacks \
    --value '{"users":[{"username":"<admin>","password":"<password>","role":"admin"},{"username":"user123","password":"user123","role":"user"}]}'  # logins + roles (CONTRACTS §14); the old single {"username","password"} = one admin
aws ssm put-parameter --name /sba/auth-secret --type SecureString --profile winterhacks \
    --value "$(openssl rand -base64 32)"                             # token-signing secret; never printed or committed

# M0 smoke (Thursday 23:00-23:45 by hand with the AWS CLI; the calls are in the §7 M0 row)
# `make smoke-aws` (tools/smoke_aws.py) wraps the same calls later and writes REDACTED JSON only to docs/evidence/:
# account ID -> <acct>, presigned URLs dropped, emails removed.
make smoke-aws

# Friday in the 14:00-16:00 review slot, once the clip script exists (W3)
make clips-polly             # the 53 English Polly clips, rendered from the laptop

# every deploy
make test && make bundle && make synth-cdk
cd infra && cdk diff --profile winterhacks
cdk deploy SbaStateful SbaCompute SbaWeb --profile winterhacks --require-approval broadening -c budgetEmail=$SBA_BUDGET_EMAIL
python tools/outputs_to_env.py > .env.aws      # bucket, table, ARNs, CloudFront domain
make web-build ENV=aws && make web-deploy
make voice-aws                                  # uploads the laptop-rendered clips + manifest to the public bucket
make push-drives                                # re-uploads local drives through the deployed API (real AWS ingest)
make parity                                     # see below
make publish-static ENV=aws                     # Replay bundles -> pub/replay/; invalidates /replay/*
# Tier 2 only: make pull-derived (copies AWS snapped.json back, so `make prove` uses the same positions)
```
- `make push-drives` sends each drive's original chunks, with its original drive ID, through API Gateway and S3 exactly
  as the phone would, **one drive at a time in `started_at` order, waiting for each execution to SUCCEED** before the
  next. That makes every Friday drive genuinely ingested and processed by AWS.
- `make parity` compares two things. (1) The DynamoDB state after the Step Functions runs against a local in-process
  run of the same drives in the same order (incremental vs incremental), which is what tests the Lambdas. (2) A laptop
  rebuild over SQLite against a laptop rebuild over DynamoDB, which tests the store adapter. Hazards and passes must be
  equal within 1e-6 (within 5 m once SnapToRoads is on, Tier 2); only IDs and processing timestamps may differ. The
  README and video claim: "Step Functions results equal the local run in the same order".

---

## 7. Migration steps, each with a working checkpoint
Each checkpoint ends with a commit and a tag (`m1-…`). **Record a local fallback take before any risky step.** If a step
fails, its port flips back to local (one env var), the demo still runs, the failure goes into `docs/LEARNINGS.md`, and
the video labels that piece LOCAL.

| step | tier | when (IST) | what flips | checkpoint (true before moving on) |
|---|---|---|---|---|
| **M0 account smoke** | 1 | **Thu 23:00-23:45**, by hand with the AWS CLI (no repo code needed) | — | Results saved as redacted JSON (§6). (1) Paid plan, and the credits visible in Billing → Credits. (2) A budget with **credits excluded**, alerts at $5 / $15 / $40. (3) `aws polly describe-voices --language-code en-IN --engine neural` lists Kajal, plus one `synthesize-speech` (one English clip); one more line checks hi-IN for Tier 2. (4) `cdk bootstrap` done. (5) **CloudFront** (run first: its account-verification block is the slowest to clear): `aws cloudfront create-distribution --origin-domain-name <any-bucket>.s3.ap-south-1.amazonaws.com --profile winterhacks` returns a distribution in `InProgress`; then disable it (`update-distribution` with `Enabled=false`) and delete it once it shows `Deployed` (Friday morning is fine). **Step Functions:** create a one-state `Pass` machine (it needs a role trusted by `states.amazonaws.com`: `aws iam create-role` with that trust policy, no permissions) and run `start-execution` once; it reaches `SUCCEEDED`; then delete the machine and the role. **Lambda:** `aws lambda get-account-settings`, with `ConcurrentExecutions` recorded. **Bedrock is not needed** (no LLM). Location and SnapToRoads are not tested tonight (Tier 2). **Any AccessDenied or verification error: open the AWS support case before midnight** (they have taken 24 h+), and set up the Amplify fallback (§2) the same night. |
| **L0 local slice** | 1 | Fri 06:00-06:45, on the overnight build | — (all local) | Phone over ngrok records a 2-min test; Export drive → AirDrop → `make import-drive`; `make process` runs it; motion rate logged in `docs/evidence/` |
| **First deploy** | 1 | written in W4-W5 (Fri 16:00-23:00); the owner deploys about **Sat 00:30** | — (phones stay on ngrok) | `SbaStateful` (2 buckets + table + budget), `SbaCompute` (the Lambdas from the real `make bundle` zip, functions may still be stubs; the 4-Task chain), `SbaWeb` (CloudFront + OAC): all `CREATE_COMPLETE`; one Lambda invoked once, running `import scipy.signal` and returning its version; result in LEARNINGS |
| **M1 hosting + ingest** | 1 | Sat 08:00-09:30 (adds the real functions to stacks that already work) | Storage → S3; store → DynamoDB; API → HTTP API + `api` Lambda with `SBA_WORKFLOW=deferred`; web → CloudFront | Phone opens the **CloudFront URL**, records a 2-min test, uploads by presigned PUT (a **rehearsal** of the ingest shot, which is filmed at M2); objects under `raw/<id>/`; drive shows `uploaded`; `make process DRIVE=<id>` on the laptop (reading S3, writing DynamoDB) publishes a pack to CloudFront. Phones switch origin only under the STACK-LOCAL §6 rule. |
| **M2 pipeline on AWS** | 1 | Sat 09:30-11:00 | Workflow → Step Functions (Detect → Merge → Publish → Finish) | `complete` starts `<drive_id>-a<attempt>`; the graph is green; DynamoDB has hazards and passes; `latest.json` on CloudFront; `make push-drives` ingests every Friday and pre-dawn drive, one at a time in order; **`make parity` equal** on them (both comparisons, §6); **film a second live 1-min upload with the CloudFront URL in frame**: its `complete` starts the execution shown in §9 item 4 (the same drive_id in both shots; this is the video's ingest shot) |
| **M3 clips, pack and Replay on CloudFront** | 1 + 1b | Sat 11:00-12:00 | voice files and Replay bundles → CloudFront (`make voice-aws`, `make publish-static ENV=aws`) | `manifest.json` + 53 mp3s on CloudFront, engine `polly-neural`; the phone caches them and warns **in airplane mode** on the CloudFront origin (a parked shot with the URL in frame first); the Replay loads from CloudFront signed out and on a phone, its numbers equal to `results/prove/replay/<drive>/eval.json` (= `make prove DRIVE=<id>`), and the plate and face blur is checked on every frame. The Replay and its bundles are finished by W7 at 11:00 (PLAN §4.1). **If the Replay is not ready at 11:00:** M3 splits; M3a (11:00-12:00) does the clips, the pack and the airplane-mode shot; M3b (12:30-13:00) does `make publish-static ENV=aws` with the Replay bundles, the signed-out check and the blur check; the outsider test moves to 13:00-14:00. |
| **Gate 2** | 1 + 1b | as soon as M3 is green; **Sat 15:00 at the latest** | — | The full demo path runs **3× in a row on the deployed stack** with no fixes (record or push a drive → Step Functions → pack on CloudFront → phone warns offline on the night/fog screen → Replay). Fail: §8, then the labelled partial fallback (§9). |
| **M4 Amazon Location base map** | optional 1 / 2 | any time Tier 1 is otherwise done; else after Gate 2 | map style → Location Maps v2 (API key, maps only, referer-restricted, expires 2027-02-28) | the dark Location base map renders with its attribution; the OSM fallback still works |
| **M5 SnapToRoads** | 2 (F26) | Sat 15:00-18:00, only after Gate 2 and the Tier 2 items above it in SPEC order | matcher → SnapToRoads + the corridor | snapped trace visible; `make pull-derived` + `make prove` report location error; `make parity` within 5 m |
| **M6 voice state machine** | 2 (parked) | same window, only if everything above is done | clips rendered on AWS | the Map state with green iterations; the same keys as the laptop render |
| **M7 routes** | 2 (F18, gated) | same window | Routes → CalculateRoutes | only if the route gate (SPEC §12.3) passed; otherwise never claimed |
| **Geofences** | 3 | after the hackathon | Geofence → Location collection; `/v1/ahead` | — |
| **Freeze** | — | Sat 18:00 | — | `make reset-demo` on AWS (run from the laptop) leaves a seeded, finished state; a fresh `git clone` runs the README steps as written; `make secrets-scan` clean |

**Named alternative if ngrok fails T9/K10:** (1) mkcert + LAN (STACK-LOCAL §6 backup) to load the app at home; (2) Sensor
Logger records S1 and the drives are imported. M1 cannot move earlier than the CDK (W4-W5). Friday drives never need the
tunnel anyway: they travel by Export drive + AirDrop.

---

## 8. AWS cut order (applied at Gate 2 without debate)
Tier 2 and 3 AWS pieces (M4-M7, geofences) simply never start if Gate 2 is at risk. Within Tier 1, nothing is cut: a
piece that is not live by Gate 2 is labelled LOCAL in the video (same code). Only one piece may fall back:
1. The live phone upload (drives enter AWS through `make push-drives`, the same API and S3 path).

**Never cut:** S3 ingest through API Gateway, the Step Functions pipeline with its Lambdas, DynamoDB, a Polly render of
the clips, CloudFront serving the pack and clips, and **the Replay bundle on CloudFront** (it is static files in the same
public bucket and distribution; if `make publish-static ENV=aws` fails, `aws s3 sync results/prove/replay/
s3://<public>/replay/ --profile winterhacks` by hand). (The Amazon Location base map is no longer on this list: it is
optional in Tier 1 and otherwise Tier 2.)

---

## 9. What the video must show of AWS (beat 2:20-2:50, plus inserts)
Running pieces, not a diagram held still. Items 1-7 are Tier 1; item 8 only if built.
1. **CloudFormation:** three stacks `SbaStateful / SbaCompute / SbaWeb`, `CREATE_COMPLETE`, in ap-south-1 (2 s).
2. **The CloudFront URL** in the phone's address bar in the M2 live-upload shot (Sat 09:30-11:00), and in the parked
   warning shot at M3 (Sat 11:00-12:00) that plays the Step Functions-built pack. The pre-dawn hero shot ran on the local
   origin: its address bar is out of frame and it is captioned "pack built by the same pipeline; AWS rebuild identical
   (make parity)". The parity output is shown in this beat (2 s).
3. **S3:** `raw/<drive_id>/chunk-00001.json.gz …` appearing after the **M2** live upload (3 s); the M1 upload is a
   rehearsal and is not used in the cut.
4. **Step Functions:** the pipeline execution graph Detect → Merge → Publish → Finish going green (6 s).
5. **CloudWatch Logs:** one line `detect drive=01JF… candidates=17 rate_hz=58.9` (2 s).
6. **DynamoDB:** one hazard item showing `state=confirmed`, `s`, `n_hit`, `n_clean`, `grade`, `advised_speed_kmh`,
   `method=table`, then its `PASS#` items (4 s).
7. **Polly:** the `voice/en-IN/` folder in the public bucket and the manifest line `"engine": "polly-neural"`, with a
   clip playing (3 s). (Tier 2: the voice state machine's Map state instead.)
8. **Only if built:** the Map page captioned "Base map: Amazon Location Service" with its data-provider attribution
   (2 s; if built: optional in Tier 1, else Tier 2); SnapToRoads snapped vs raw (Tier 2).
9. **The README's "Where AWS fits" table:** service | job | why this one | file path | live or built-not-live. Every row
   has a shot above.

**Labelled partial fallback.** If a piece isn't live on AWS by Gate 2, its shot is labelled LOCAL (same code), and the
video still shows at least one real-account Step Functions run and one Polly render. Every shot is reproducible from the
seeded state after `make reset-demo`, so takes can be re-shot.

---

## 10. AWS-side risks
- **Account access.** Polly or Location may be gated on a new or Indian-billing account (UNVERIFIED). M0 surfaces it on
  Thursday night; a support case takes 24 h+, so it is filed before midnight and resolves by about Friday night, before
  M1. Gate 1 never waits on it (it accepts the labelled `say` pack).
- **SnapToRoads quality on Bengaluru roads** (UNVERIFIED; Tier 2). Tier 1 doesn't depend on it.
- **Account quotas:** new accounts have reduced Lambda concurrency and memory (documented). Nothing large is requested.
- **Prices** for Polly (and Location, Tier 2) per request are UNVERIFIED; expected negligible at this volume.
- **Time:** the product lands on AWS Saturday morning, after the local gate. This is the price of local-first. The
  account smoke (Thursday) and the first deploy (Friday night) move first contact earlier, so Saturday's deploy only
  adds functions to stacks that already work. If M2 slips past Saturday 11:00, the
  drives still sit on disk (or in S3) and are processed later with `make process` against AWS; `make parity` keeps that honest.

## Sources
- Location endpoints and quotas: https://docs.aws.amazon.com/general/latest/gr/location.html
- SnapToRoads: https://docs.aws.amazon.com/location/latest/APIReference/API_SnapToRoads.html ; pricing buckets:
  https://docs.aws.amazon.com/location/latest/developerguide/routes-pricing.html
- CalculateRoutes: https://docs.aws.amazon.com/location/latest/APIReference/API_CalculateRoutes.html
- ForecastGeofenceEvents (no heading input, at most 20 results):
  https://docs.aws.amazon.com/location/latest/APIReference/API_WaypointGeofencing_ForecastGeofenceEvents.html
- Geofence entry limits and batch size:
  https://docs.aws.amazon.com/location/latest/APIReference/API_WaypointGeofencing_BatchPutGeofenceRequestEntry.html ,
  https://docs.aws.amazon.com/location/latest/APIReference/API_WaypointGeofencing_BatchPutGeofence.html
- API keys: https://docs.aws.amazon.com/location/latest/developerguide/using-apikeys.html
- Polly voices and regions: see §1
- Budgets IncludeCredit: see §5
- Lambda limits: https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html
- UNVERIFIED (from memory): Step Functions 256 KiB payload (https://docs.aws.amazon.com/step-functions/latest/dg/service-quotas.html);
  HTTP API 10 MB payload (https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-quotas.html)
