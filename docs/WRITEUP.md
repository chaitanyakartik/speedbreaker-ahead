# Speed-Breaker Ahead: submission write-up (draft)

## The problem
Indian roads are full of speed breakers that are unpainted and unsigned. On a dark winter morning, or in fog, a driver
often sees one only when the car hits it. That jolt damages cars, throws passengers and scares two-wheeler riders. Map
apps rarely show breakers, and when they do, someone typed them in by hand.

## What we built
Speed-Breaker Ahead turns any phone in a car into a breaker sensor. While you drive, the web app records the phone's
motion sensors and GPS. After the drive, the recording is uploaded and a detector finds the jolts that look like
breakers: long, smooth and strong enough, judged on the car's vertical axis after filtering out engine buzz. Drives from
many phones are merged into one shared map, where a breaker seen on several drives becomes *confirmed*.

The next driver on that road hears "speed breaker ahead" 100 to 300 m before it, timed to their speed so there is room to
brake. The map is cached, so warnings work without signal. The app also has a Live map that shows breakers as you pass
them, a Navigate screen that compares routes by breakers on the way, and a crash countdown that sends your location to
our backend if you don't answer.

## How we used AWS
Everything is serverless in Mumbai (ap-south-1), defined with CDK. Amplify Hosting serves the app. API Gateway and
Lambda run the API. Phones upload straight to S3 with presigned URLs. Each drive starts a Step Functions pipeline of four
Lambda steps (detect, merge, publish, finish) that run numpy and scipy on arm64. DynamoDB holds drives, breakers and
passes. Amazon Location Service draws the map and calculates routes. SSM Parameter Store keeps the secrets, and an AWS
Budget watches the cost. The same code runs on a laptop behind local adapters, so the detector was tested without AWS.

## Results, with limits
We labelled 4 drives by hand and tested the map rule on each drive after tuning it on the other three. On main roads it
found 9 of 10 breakers, 9 of 11 alerts were real, and it raised 0.31 false alarms per km. That is a small test of 10
breakers, so one breaker moves recall by 10 points. Slow, crowded streets are harder, the live detector on the phone is
less accurate than the map, and the app cannot yet tell potholes from other bumps. Navigate's road quality is simulated;
only the breakers are real. All figures: `results/calibration-2026-12-19/RESULTS.md`. A small logistic-regression model
also scores each bump; its held-out numbers are in `results/ml-2026-12-20/RESULTS.md`.

## What's next
More labelled drives from more cars, buses and two-wheelers; a pothole classifier using roll and the direction of the
first jolt; tuning the live detector to the calibrated rule; Hindi voice; and an alert route that reaches a contact
after a crash.

## Built with Claude Code
This project was built with Claude Code for design docs, code, tests and reviews. What the owner decided and what was
caught along the way is in `CONTRIBUTIONS.md`.
