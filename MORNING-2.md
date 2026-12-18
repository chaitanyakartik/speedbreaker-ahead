# Morning brief, 2026-12-19

> **Update 19 Dec, early morning: DEPLOYED.** Backend (SbaCompute) and the web app are live on the link below. Checked on
> the live link: login works (wrong password 401, no token 401), the login token passes through the Amplify proxy,
> `/packs/blr/latest.json` 200, your 4 laptop drives were pushed and every Step Functions run SUCCEEDED, Home lists them,
> and the bus drive opens on the Amazon Location map in a real Chrome at phone size. SbaMaps (narrower map-key website
> list) was refused by AWS; the old key keeps working. Known issue: the drive map gets cluttered when zoomed out on a
> drive with many live events (111 on the bus drive). Sections 2-4 below were written before the deploy.


**Read this first:** the AWS link still runs the old version. Tonight's login, themes, past drives and the fixes below
are all built, tested and committed on branch `calib-live`, but they are not deployed. That takes the commands in
section 4, in that order. Until you run them, the link shows the old app.

## 1. The link and the login
- Link: https://main.d1ffa2n9l81sv7.amplifyapp.com (open it in Chrome on the phone).
- Login, after the deploy: username `admin123`, password `admin123`. There is one shared team account.
- **Name the phone.** On Home, while the phone has no name, a "Name this phone" card is at the top. Type a name and tap
  Save. Settings can change it later. Every new drive carries the name.
- **Switch the look.** On Home, tap **Look** and pick Cockpit, Vivid or Sign. The change is instant and the phone remembers it.
- **Your drives vs your teammates' drives.** Past drives from this phone have a coloured bar on the left and say
  "This phone". Every other phone gets its own colour dot. The Phone chips filter the list to one phone, and the Stage chips filter by Survey,
  Live map or Warn.

Screenshots of the Live map screen, one per look. These were taken on the laptop (local server, Amazon map tiles,
simulated GPS), not on the AWS link:
[Cockpit](docs/evidence/morning-2/local-cockpit-live.png) ·
[Vivid](docs/evidence/morning-2/local-vivid-live.png) ·
[Sign](docs/evidence/morning-2/local-sign-live.png)

## 2. What works, and how it was checked
On the AWS link today, checked with plain web requests:
- The pages load (200). `/v1/health` and `/v1/hazards` answer through the link (200). That is the **old** backend.

On the laptop, with tonight's code (none of this is on AWS yet):
- The full phone flow in headless Chrome, all three looks, run end to end by `web/e2e/app.spec.mjs` (67 checks, all pass):
  - log in
  - Survey with taps, then Stop: the drive uploads by itself
  - it shows in Past drives as "This phone"
  - the drive map shows the track and marks
  - Live map pops a breaker and the crash screen appears; I'm OK dismisses it
  - the Warn screen opens
- These test scripts also pass: `record`, `live`, `pulse` and `demo`. The `make prove` command passes.
- Automated tests: Python 341 passed, 1 skipped; web 213 passed.
- Fixed tonight:
  - **A false crash alarm.** A speed breaker followed by a normal stop no longer starts the crash countdown.
  - **Long drives failing to upload.** A long Live map drive could not be saved on AWS: each drive record has a size limit, and a long drive passed it. The upload then retried forever. The drive record now keeps only counts.
  - **Slow upload status.** While a drive is still processing, the phone's status check no longer reads every recorded chunk.
  - **Privacy trim.** When the trim is on, it now also removes the live-event positions near your start and end.
  - Missing `/packs` and `/voice` routes: the deploy script now sets up the link's routing rules, including these two.
  - The map key's website list is narrowed from every amplifyapp.com site to this app's link (plus the laptop). This is not deployed yet, and AWS still accepts requests that send no website at all.
- The design fixes below came from a check of all three looks against the drafts:
  - The drive map draws offline-detector marks as a solid square, so they look different from the live ones, and the legend uses the same marks.
  - The survey buttons say "Speed breaker" and "Good road" on one line, and the stop button says "Hold 2 s to stop".
  - The speed area shows "No GPS" when there is no location yet.
  - Error messages are easier to read and say what to do.
  - The Survey and Live map tiles on Home now have different icons.

## 3. What does not work or is not tested yet
- **Nothing from tonight is live on AWS** (see the top). Not tested on AWS yet:
  - logging in
  - the past drives list
  - the drive map
  - the new routing rules
  - whether the link passes the login token through to the backend
- **Warn on AWS:** the public storage folder for map packs is empty, so `/packs/blr/latest.json` gives 404 today. Warn has no
  mapped breakers there until a processed drive publishes a pack. This is expected but not checked.
- **Crash detection trade-off.** A hit that maxes out the phone's sensor, followed only by the car stopping, no longer counts as a crash. It also needs a tumble or a lasting change in the phone's angle. A straight-on crash on a phone that maxes out can therefore be missed. Nothing was tuned on real crashes, because there are none.
- The `upload` test script is still broken: it was written before the login and needs a rewrite. The privacy trim of live
  events has no unit test of its own.
- The Location key change (section 4, step 1, the SbaMaps command) might be refused by AWS on a key that was used recently. If so, the fix is a one-line setting in `infra/stacks/maps_stack.py`. The other stacks are not affected.

## 4. What you need to do
1. Build the Lambda code, then deploy the backend from the repo root. The backend has to go first, because the new web needs the new login:
   ```
   make bundle
   cd infra && AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 npx cdk deploy SbaStateful SbaCompute --require-approval never -c budgetEmail=<your email>
   AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 npx cdk deploy SbaMaps --require-approval never -c budgetEmail=<your email>
   cd ..
   ```
   SbaMaps is a separate command so that, if AWS refuses the map key change, it is clear the backend still deployed.
2. Check through the link, before deploying the web, that login works and that the login token reaches the backend:
   ```
   T=$(curl -s -X POST -H 'content-type: application/json' --data '{"username":"admin123","password":"admin123"}' https://main.d1ffa2n9l81sv7.amplifyapp.com/v1/auth/login | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
   curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $T" https://main.d1ffa2n9l81sv7.amplifyapp.com/v1/drives
   ```
   The second command must print `200`. If either fails, stop here: the new web would lock everyone out or loop back to
   the login page.
3. Deploy the web (this also sets the `/v1`, `/packs` and `/voice` routing):
   ```
   AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 SBA_AMPLIFY_APP=d1ffa2n9l81sv7 bash tools/amplify_deploy.sh
   ```
4. Optional: run `make push-drives` to put your laptop drives on AWS. Check first that it only sends real drives.
5. **Before the repo goes public at submission, change the password in SSM `/sba/login`.** The docs say
   `admin123`, so anyone could log in and see every drive's GPS track.
6. Confirm the AWS budget alert email, if you have not already.
7. Optional: open an AWS Support case to unlock CloudFront, if you want the SbaWeb stack. The app works on Amplify without it.
8. **Survey drive checklist** for the car run:
   - Log in on the phone and name it.
   - Put the phone in a holder.
   - Open Survey and tap Start before you move.
   - Drive at 20+ km/h.
   - The passenger taps Speed breaker at every breaker and Pothole at every pothole, and turns Good road / Bad road on and off for the stretches.
   - At the end, Hold Stop for 2 s. The drive uploads by itself, and Home shows it as "This phone" when it is processed.

## 5. Decisions waiting for you
- **Pick a look** (Cockpit, Vivid or Sign) for the demo video and screenshots. All three work. The others can stay as options.
- **The login password.** You said "admin one two three, password one two three". It is set to `admin123` / `admin123`. If you meant
  something else (e.g. `admin123` / `123`), it is a one-line change in SSM `/sba/login`. That is also the step-5 password change before the repo goes public.
- **Default Past drives filter.** It shows all phones by default. It could start on "This phone" instead, if you mostly want your own drives.
