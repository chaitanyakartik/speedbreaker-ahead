# AWS architecture

Serverless only, all in **ap-south-1 (Mumbai)**, defined with AWS CDK (Python) in [`infra/`](../infra/). Every AWS piece
sits behind a port in `sba/ports.py`, with a local adapter in `sba/adapters/local/` and an AWS one in
`sba/adapters/aws/`, so the whole system also runs on a laptop with no AWS account. Design and deviations:
[AWS-MIGRATION.md](AWS-MIGRATION.md).

```mermaid
flowchart LR
  phone["Phone (PWA)<br/>recorder, live detector, warner"]
  amp["Amplify Hosting<br/>web app + rewrites"]
  api["API Gateway HTTP API"]
  apifn["Lambda: Api"]
  raw[("S3: raw bucket<br/>raw chunks + derived/")]
  pub[("S3: public bucket<br/>packs, voice")]
  ddb[("DynamoDB: sba table<br/>drives, hazards, passes")]
  sfn["Step Functions pipeline"]
  det["Lambda: Detect"] --> mer["Lambda: Merge"] --> pubfn["Lambda: Publish"] --> fin["Lambda: Finish"]
  loc["Amazon Location<br/>map tiles + routes"]
  ssm["SSM Parameter Store<br/>login, auth secret, passcode"]

  phone -->|loads app| amp
  phone -->|/v1, /packs, /voice| amp --> api --> apifn
  phone -->|presigned PUT chunks| raw
  phone -->|map tiles, API key| loc
  apifn --> ddb
  apifn --> ssm
  apifn -->|CalculateRoutes| loc
  apifn -->|start execution| sfn
  sfn --> det
  det --> raw
  apifn -->|packs, voice| pub
  mer --> ddb
  pubfn --> pub
```

## Services and where they are defined
| service | job | defined in |
|---|---|---|
| **Amplify Hosting** | serves the built PWA; rewrites `/v1/*`, `/packs/*`, `/voice/*` to the API | `tools/amplify_deploy.sh`, `infra/amplify-rules.json` |
| **API Gateway (HTTP API)** | `sba-api`, one Lambda integration, stage throttling | `infra/stacks/compute_stack.py` (SbaCompute) |
| **Lambda: Api** | login, drive upload URLs, drive list/detail, packs, Navigate (`sba/api/lambda_http.py`) | `infra/stacks/compute_stack.py` |
| **Lambda: Detect, Merge, Publish, Finish, MarkFailed** | the pipeline steps (`sba/lambdas.py`), Python 3.12 arm64, numpy + scipy bundle | `infra/stacks/compute_stack.py` |
| **Step Functions** | one execution per uploaded drive: Detect -> Merge -> Publish -> Finish, any failure -> MarkFailed | `infra/stacks/compute_stack.py` |
| **S3** | raw bucket (phone chunks by presigned PUT, plus `derived/` track and detections) and public bucket (packs, voice) | `infra/stacks/stateful_stack.py` (SbaStateful) |
| **DynamoDB** | one table `sba` (pk/sk): drives, hazards, passes | `infra/stacks/stateful_stack.py` |
| **Amazon Location Service** | Maps v2 tiles through an API key limited to this app's domain; Routes v2 `CalculateRoutes` for Navigate | `infra/stacks/maps_stack.py` (SbaMaps), `sba/adapters/aws/location_routes.py` |
| **SSM Parameter Store** | `/sba/login`, `/sba/auth-secret`, write passcode (SecureString, read by the Api Lambda) | referenced in `infra/stacks/compute_stack.py` |
| **CloudWatch Logs** | one-week log groups per Lambda and for the state machine | `infra/stacks/compute_stack.py` |
| **AWS Budgets** | monthly budget with email alerts, credits excluded | `infra/stacks/stateful_stack.py` |

Not live: `infra/stacks/web_stack.py` (SbaWeb, CloudFront + S3) is kept in code. CloudFront was blocked on the new
account pending AWS verification, so Amplify Hosting serves the app instead (AWS-MIGRATION.md, 2026-12-18 deviation).
Amazon Polly is designed in for the voice clips (`make clips-polly`); see AWS-MIGRATION.md for its status.

## One drive, end to end
1. The phone records and keeps chunks in IndexedDB.
2. `PUT /v1/drives/{id}` -> Api Lambda writes the drive item to DynamoDB.
3. For each chunk: `POST .../chunks/{seq}/url` returns a presigned S3 URL; the phone PUTs gzip bytes straight to the raw bucket.
4. `POST .../complete` -> Api Lambda starts a Step Functions execution.
5. **Detect** reads the raw chunks, runs `sba/core/detect`, writes derived files (track, detections) under `derived/` in the raw bucket.
6. **Merge** clusters the detections into hazards and records passes in DynamoDB (`sba/core/geo`, `sba/core/trust`).
7. **Publish** builds the pack (`sba/core/pack.py`) and writes it to the public bucket.
8. **Finish** marks the drive done; the phone's status poll sees "processed".
9. Every phone fetches `/packs/blr/latest.json` (Amplify -> API -> S3) and warns from it offline.

## Cost
From [AWS-MIGRATION.md](AWS-MIGRATION.md) §5: an AWS Budget with credits excluded, a $10/month budget with alerts at
$5 / $8 / $10, a target of at most $1/day idle, no NAT gateway, ALB, EC2 or RDS, API stage throttling and a per-token
rate limit on Navigate (60 calls/hour, cached 10 minutes) so map routing cannot run up a bill.
