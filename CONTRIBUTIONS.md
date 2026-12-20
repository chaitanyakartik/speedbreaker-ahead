# Contributions

## What I did

**The idea.** I came up with the concept: a phone in a car that feels the road, so drivers in winter fog and other
low-visibility conditions get warned about speed breakers and bad patches before they can see them. From the start
I framed it as a crowd system. Many drivers contribute, the map keeps updating, and each mark shows how fresh it is.
I checked prior work (pothole reporters, navigation apps, two-wheeler bump alerts) and decided where this project
had to differ: any phone senses the road, everyone shares one map, and the warning matches your speed.

**The product spec.** I wrote the use case and the spec it grew from:
- **Two phases.** First recording: drivers build the map of breakers and potholes. Then usage: the map warns the next
  driver. Later I split recording into a survey stage (ground truth) and a map stage (the detector at work), and
  named the stages.
- **What each screen shows.** While driving: your direction, your speed, and a pop-up the moment you cross a bump.
  For later drivers, a map interface that warns ahead. Navigate compares routes by the breakers on them.
- **Road ratings.** Rate stretches of road as good or bad from how bumpy they are. Navigate carries this as a
  labelled simulated layer for now.
- **Offline use** once the map is on the phone.
- **Crash detection** as a second use: fog causes crashes, and a phone can feel one.
- **Build tiers.** I set what had to work first for a hackathon prototype and what could wait. I also decided the
  visual demo deserved real time.

**Sensors and the platform.** I chose the sensing approach: fuse the phone's gyroscope and accelerometer with GPS
position and vehicle speed to estimate where each speed breaker or pothole is and how severe it is. Direction of
travel matters, so it's recorded with every mark. I planned a dashcam as an optional aid during recording. I made it
a web page, so drivers need no install and no extra hardware. I checked whether a native app was needed and kept the
web app once it was clear it didn't limit sensors, GPS or maps.

**Architecture and AWS.** I chose to build and test everything locally first, then move to AWS fully serverless,
with no LLM in the product. The AWS design: Amplify Hosting, API Gateway and Lambda, phones uploading straight to S3,
a Step Functions pipeline per drive, DynamoDB for the map, Amazon Location for maps and routes, all defined in CDK.
I set up the AWS account and deployed it. When CloudFront was blocked on the new account, we moved hosting to
Amplify.

**Features I added from testing.** After the first real rides I specified:
- a calibration step: 10 to 20 seconds on a flat road, so each phone and vehicle gets its own noise baseline;
- a live feed while recording, showing each bump and its severity as it happens;
- a labelling interface for ground truth: a toggle for good and bad stretches, one-tap buttons for breakers and
  potholes;
- one simple login, separate user and admin views, a guest entry for judges, and tagging each recording with the
  phone that made it so team members' drives stay apart;
- bus as its own vehicle class, the Road map, Navigate, the crash countdown, and a small ML model with a /metrics page
  that shows the evidence.

**Real-world data.** I recorded real drives by bus and by car around Bengaluru and labelled the speed breakers by
hand. The first rides taught me what bad data looks like: a phone held in the hand, stop-start traffic, very low
speed. So I changed how we record: phone on the seat or in a holder, a clean stretch at a steady 20 to 40 km/h. My teammates also recorded test drives on their own phones, which is why every recording carries the phone that made it.

**Evaluation.** I chose a test that keeps the numbers honest: leave-one-drive-out, with a protocol written before any
tuning and one drive held back. The test showed the calibrated rule beating the ML models (9 of 10 main-road breakers,
against 7 of 10 and 3 of 10), so the rule decides the map and the model adds a confidence score.

**Demo and docs.** I recorded the demo video, shaped the judge-facing documentation, and decided what goes public.

## Tools

I built this with Claude Code as my AI coding tool. It turned my specs into code, tests and docs, and I reviewed the
work, tested it on real roads and in the browser, and decided every change. Design notes from the build are in
`docs/LEARNINGS.md`.
