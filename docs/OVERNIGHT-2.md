# Overnight 2 (Fri 18 → Sat 19 Dec): plan

Owner's phases (2026-12-18): **Survey** = ground-truth drives (label taps). **Map** = the detector running live on a map.
**Warn** = the running app that alerts ahead (+ crash detection).

Decisions by the owner tonight: deploy to AWS with the root login of the `winterhacks` profile (Free plan, $100 credit,
budget $10/month to the owner's Gmail); Amazon Location Service maps; upload passcode set in SSM; demo phone Android
Chrome; crash detection for bike and car; UI built with the impeccable skill.

## Work
1. AWS: cdk bootstrap, SSM passcode, deploy SbaStateful/SbaCompute/SbaWeb, Amazon Location API key (maps only,
   referer-restricted), web on CloudFront, drives upload to AWS. The phone stops depending on the laptop and ngrok.
2. Map stage (`/live`): full-screen map that follows the car, heading arrow, big speed, live detections as symbols
   (speed breaker / pothole / bump) with a short pop-up.
3. Survey stage (`/record`): the same map above the label pad; taps show as pins.
4. Live detector: follow the offline rules (rough rule scaled by speed, breaker = long + smooth), from the bus drive.
5. Crash detection (Warn stage): impact + tumble/stillness → full-screen alert with a 30 s "I'm OK" countdown; logged.
6. Morning brief: what works, what was verified on AWS, what the owner must do.

## Update 22:50 (owner answers)
- **All three design drafts become real, switchable themes** in the app (Night cockpit / Vivid signal / Road sign); the owner
  tries them on the phone and picks later. Drafts: `docs/design-drafts/`.
- **Login:** one shared username/password, `admin123` / `admin123` (owner's choice; kept in SSM, not in the repo).
- **Past drives:** every drive uploads to AWS at Stop, tagged with its **stage** (survey / map / warn) and the phone's
  **device ID + a short phone name** set once on the phone. Home lists past drives with filters by phone and stage; a drive
  opens on the map (track, taps, live events, detections).
- Warn stage needs `/packs/*` on Amplify: served through the API.
- Done already tonight: AWS Stateful + Compute live, web on Amplify (CloudFront blocked pending account verification),
  Amazon Location key, crash detector + session (b1227c2), live detector rules (60acca2, 42fb062).
