# Speed-Breaker Ahead: submission write-up (draft)

## The problem
Indian roads are full of speed breakers that are unpainted and unsigned. On a dark winter morning, or in fog, a driver
often sees one only when the car hits it. Navigation apps such as Waze warn about bumps from map data, not by sensing
the road.

## What we built
Speed-Breaker Ahead turns any phone in a car into a breaker sensor. While you drive, the web app records the phone's
motion sensors and GPS. After the drive, the recording is uploaded and a detector finds the jolts that look like
breakers: long, smooth and strong enough, judged on the car's vertical axis after filtering out engine buzz. Drives from
many phones are merged into one shared map, where a breaker seen on several drives becomes *confirmed*.

The next driver on that road hears "speed breaker ahead" 100 to 300 m before it, timed to their speed so there is room to
brake. The map is cached, so warnings work without signal. The app also has a Live map that shows breakers as you pass
them, a Navigate screen that compares routes by breakers on the way, and a crash countdown that tries to send your
location to our backend if you don't answer (no SMS yet, and the backend alert route is not built).

## How we used AWS
Everything is serverless in Mumbai (ap-south-1), defined with CDK. Amplify Hosting serves the app; API Gateway and
Lambda run the API. Phones upload straight to S3. Each drive starts a Step Functions pipeline of four Lambda steps
(detect, merge, publish, finish). DynamoDB holds drives and breakers. Amazon Location Service draws the map and
calculates routes. SSM keeps the secrets and AWS Budgets watches the cost. The same code runs on a laptop behind local
adapters.

## Results, with limits
We labelled 4 drives by hand and tested the map rule on each drive after tuning it on the other three. On main roads it
found 9 of 10 breakers, 9 of 11 alerts were real, and it raised 0.31 false alarms per km. That is only 10 breakers.
Slow streets are harder, the live phone detector is less accurate than the map, and potholes are not yet told apart
(the map and warnings carry breakers only). Navigate's road quality is simulated;
only the breakers are real. All figures: `results/calibration-2026-12-19/RESULTS.md`. A small logistic-regression model
also scores each bump; its held-out numbers are in `results/ml-2026-12-20/RESULTS.md`.

## What's next
More labelled drives from more vehicles; a pothole classifier; the live detector on the calibrated rule; Hindi voice;
and a crash alert that reaches a contact.

## Built with Claude Code
Built with Claude Code (design docs, code, tests, reviews). Who decided what: `CONTRIBUTIONS.md`.
