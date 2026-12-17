# Speed-Breaker Ahead

> Know every speed breaker before you see it: a phone in the car senses breakers, many drives merge into one severity
> map, and the phone speaks a warning ahead, offline, at night or in fog.

_Screenshot: TODO (Tier 1b, F23). No image until a real one exists._

**Status (Dec 18, early morning):** Tier 1 local prototype under construction. Nothing below is a measured result yet.
Every number in this README will be read from `results/prove/` (real labelled drives), never typed in.

## The user and the moment
TODO (SPEC §2.1): an airport-cab driver on a 4:30-6:30 am December run through dark, unlit Bengaluru roads.

## Judge route (90 seconds)
TODO (Tier 1b): open the laptop landing page → "Watch a real drive" → the Replay → `make prove`.

## Screenshots
TODO (Tier 1b, F23): 5+ real screenshots.

## Architecture
TODO (Tier 1b, F23): diagram. Until then: `docs/STACK-LOCAL.md` §3.

## Where AWS fits
| service | job | why this one | file path | live or built-not-live |
|---|---|---|---|---|
| TODO | filled in at Gate 2 (AWS-MIGRATION §9) | | | |

## The hard part, and the proof
`make prove` prints per-pass breaker precision and recall with n and Wilson 95% intervals on labelled test laps never
used for tuning. **No labelled real test drives exist yet**, so today it prints "no labelled real test drives yet".

`make prove-sim` runs the same detector on SIMULATED drives. Its output is a plumbing check, labelled SIMULATED, and is
never quoted as accuracy.

## Data sources and what is simulated
- Real drives: none committed yet.
- SIMULATED: `sba/sim/synth_drive.py` generates synthetic drives for tests only; every record says `provenance: SIMULATED`.

## Built / not built
TODO at Gate 1 and Gate 2. See `MORNING.md` for the overnight state. Shared data shapes: `docs/CONTRACTS.md`.

## Run it yourself
```
make setup
cp .env.example .env      # fill ports, passcode, ngrok domain
make test                 # unit + contract tests, no network, no AWS
make prove-sim            # SIMULATED plumbing check -> results/prove-sim/
make preview              # API + the built app; `make tunnel` in a second terminal for the phone
```

## Credits
See `THIRD_PARTY.md`. Map data © OpenStreetMap contributors (ODbL).

## AI tools used
Built with Claude Code (design docs, code, tests). What the owner decided and what was caught is in `CONTRIBUTIONS.md`.
