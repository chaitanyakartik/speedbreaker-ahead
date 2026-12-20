# Drive check 2026-12-19: the breaker rule on main roads

Produced by `score.py` in this folder (`python3 -I score.py`, or `--offline` to re-score from the saved `raw-<id>.json`).
Definitions are those in `SPEC.md`. No threshold was changed: RULE = hit_len_m >= 1.0 and hf_frac < 0.25 (live events with no hf use the length test alone). Bands come from the median track speed over t±15 s: MAIN >= 20 km/h, MID 15-20, SLOW < 15.

## Headline: MAIN band (>= 20 km/h)

| drive | MAIN min / km | breaker taps | caught RULE offline | caught RULE live | caught notable live | RULE offline flags | false: on pothole tap | false: on no tap |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| car 16:43 `...NW06103XQEK87DT` | 0.0 / 0.00 | 0 | - | - | - | 0 | 0 | 0 |
| car 17:03 `...TNJ2XJTDP5GCSD9MW` | 6.2 / 3.03 | 6 | **6/6** | 1/6 | 1/6 | 14 | 1 | 7 |
| bus (tuned on) `...ZJW8WVYA7GN37P348P` | 5.3 / 2.52 | 3 | 3/3 | 3/3 | 0/3 | 3 | 0 | 0 |

## What it means for main roads (5 lines)
1. Offline, the rule catches every main-road breaker on the new car drive (6/6, 21-31 km/h) plus 3/3 on the bus, so recall holds on a new vehicle and a new day.
2. It also flags 8 other spots on 3.03 km of main road in the 17:03 drive (about 2.6 per km); the bus drive had none. One of the 8 is very likely the breaker the owner missed: at t=506.5 s (12.9550847, 77.6878536) the owner tapped "pothole", and the bus drive has a breaker tap 4 m away (t=519.4 s). Without it, 7 unexplained flags (about 2.3 per km), all class=breaker with jolt_peak 1.6-3.7, lower than the 6 real ones (3.5-7.5).
3. The live rule on the phone misses 5 of 6 main-road breakers in the car: the live events there have hit_len 1.3-1.9 m but hf_frac 0.26-0.91 (offline sees the same bumps at hf 0.02-0.23), so the live hf test fails. Only one breaker (t=687.6 s) was notable on the phone.
4. The 16:43 drive is all slow lane (no minute at >= 20 km/h), so it says nothing about main roads; its 4 breaker taps are 0/4 offline and its 4 RULE flags are off-tap, all at 7-14 km/h, which is the out-of-scope gully case.
5. The main-road sample is small (9 breaker taps, 5.6 km over two drives); the false-flag rate rests on one drive. The live/offline hf gap is a measured difference, not yet explained.

Note: the API reports the "bus" reference drive as `vehicle: car, mount: seat` (drive.json), not bus.

## How "caught" and "false" are counted
Taps (breaker and pothole together, in time order) are matched one-to-one to the unused event in [tap-4.0 s, tap+1.5 s] closest to tap-1.0 s, as `tools/label_match.py` does. "With any event" matches against all events of that stream; "caught by X" matches against only the events that pass X. A flagged event left matched to a pothole tap or to no tap is a false flag.

## Missed-breaker candidates on main roads (17:03 drive), cross-checked against breaker taps from all 3 drives
| t_s | lat, lon | km/h | on | nearest breaker tap on any drive |
|---:|---|---:|---|---|
| 348.6 | 12.9560353, 77.6932451 | 24 | no tap | 69 m (16:43 drive, t=79.9) |
| **506.5** | 12.9550847, 77.6878536 | 25 | pothole tap | **4 m (bus drive, t=519.4)** |
| 523.2 | 12.9549266, 77.68656 | 36 | no tap | 139 m |
| 707.5 | 12.9561429, 77.6764304 | 39 | no tap | 130-148 m |
| 709.1 | 12.9562171, 77.6762855 | 39 | no tap | 130 m |
| 766.7 | 12.9578118, 77.6723694 | 37 | no tap | 62 m (same drive, t=774.2) |
| 803.1 | 12.9580275, 77.6696254 | 35 | no tap | 228 m |
| 822.3 | 12.9580933, 77.6679345 | 33 | no tap | 411 m |

# Full tables per drive and band

## car 16:43 (new): `01MA703T6NBNW06103XQEK87DT`

car/seat, 5.08 min, 0.813 km (API); 4 breaker taps, 11 pothole taps, 29 offline detections, 48 live events.

### Time and distance per band (track, 30 s median speed context)

| band | minutes | km |
|---|---:|---:|
| MAIN | 0.0 | 0.00 |
| MID | 0.4 | 0.13 |
| SLOW | 4.3 | 0.68 |
| UNKNOWN | 0.0 | 0.00 |

### Breaker taps and flags per band

| band | breaker taps | with any offline event | caught RULE offline | caught class=breaker | with any live event | caught RULE live | caught notable live | RULE offline flags | false: on pothole tap | false: on no tap | RULE live flags | false: on pothole | false: on no tap |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MAIN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| MID | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| SLOW | 4 | 1 | 0 | 0 | 3 | 1 | 0 | 4 | 2 | 2 | 1 | 0 | 0 |
| UNKNOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| ALL | 4 | 1 | 0 | 0 | 3 | 1 | 0 | 4 | 2 | 2 | 1 | 0 | 0 |

Other flag sets, ALL bands (flags / on breaker / on pothole / on no tap): off_cls 4/0/2/2; live_notable 0/0/0/0; live_kind 1/1/0/0

### Breaker taps, one by one

| t_s | band | km/h | lat | lon | offline RULE event (len, hf, peak) | live RULE | notable |
|---:|---|---:|---:|---:|---|---|---|
| 79.9 | SLOW | 10 | 12.9560236 | 77.6938859 | no (nearest any: breaker, 1.9552, 0.0702, 3.4859) | no | no |
| 147.2 | SLOW | 8 | 12.9547774 | 77.69436 | no (no event) | no | no |
| 159.4 | SLOW | 8 | 12.9547886 | 77.6946189 | no (no event) | no | no |
| 178.7 | SLOW | 6 | 12.95466 | 77.6950264 | no (no event) | yes | no |

### RULE-flagged offline detections NOT on a breaker tap (candidates for the missed breaker)

| t_s | lat | lon | band | km/h | hit_len_m | hf_frac | jolt_peak | class | on |
|---:|---:|---:|---|---:|---:|---:|---:|---|---|
| 78.6 | 12.9560465 | 77.6938767 | SLOW | 10 | 1.9552 | 0.0702 | 3.4859 | breaker | pothole |
| 102.5 | 12.955434 | 77.6938657 | SLOW | 14 | 1.5555 | 0.2251 | 1.8831 | breaker | no tap |
| 174.7 | 12.9546788 | 77.6949584 | SLOW | 7 | 1.8907 | 0.0893 | 4.7323 | breaker | pothole |
| 220.0 | 12.9545903 | 77.6955295 | SLOW | 9 | 1.4731 | 0.1182 | 3.0569 | breaker | no tap |

## car 17:03 (new): `01MA718YETNJ2XJTDP5GCSD9MW`

car/seat, 13.98 min, 3.753 km (API); 6 breaker taps, 6 pothole taps, 64 offline detections, 121 live events.

### Time and distance per band (track, 30 s median speed context)

| band | minutes | km |
|---|---:|---:|
| MAIN | 6.2 | 3.03 |
| MID | 0.7 | 0.22 |
| SLOW | 7.1 | 0.50 |
| UNKNOWN | 0.0 | 0.00 |

### Breaker taps and flags per band

| band | breaker taps | with any offline event | caught RULE offline | caught class=breaker | with any live event | caught RULE live | caught notable live | RULE offline flags | false: on pothole tap | false: on no tap | RULE live flags | false: on pothole | false: on no tap |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MAIN | 6 | 6 | 6 | 6 | 6 | 1 | 1 | 14 | 1 | 7 | 1 | 0 | 0 |
| MID | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| SLOW | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 3 | 0 | 0 | 0 |
| UNKNOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| ALL | 6 | 6 | 6 | 6 | 6 | 1 | 1 | 18 | 2 | 10 | 1 | 0 | 0 |

Other flag sets, ALL bands (flags / on breaker / on pothole / on no tap): off_cls 24/6/2/16; live_notable 1/1/0/0; live_kind 1/1/0/0

### Breaker taps, one by one

| t_s | band | km/h | lat | lon | offline RULE event (len, hf, peak) | live RULE | notable |
|---:|---|---:|---:|---:|---|---|---|
| 549.9 | MAIN | 31 | 12.9546968 | 77.684074 | yes (nearest any: breaker, 1.5909, 0.092, 3.4871) | no | no |
| 660.5 | MAIN | 25 | 12.9545392 | 77.6798384 | yes (nearest any: breaker, 2.0105, 0.2319, 6.3783) | no | no |
| 687.6 | MAIN | 31 | 12.95539 | 77.6779638 | yes (nearest any: breaker, 2.4565, 0.024, 7.5155) | yes | yes |
| 723.8 | MAIN | 21 | 12.9567356 | 77.675203 | yes (nearest any: breaker, 1.9907, 0.0799, 3.5723) | no | no |
| 741.4 | MAIN | 22 | 12.9570135 | 77.674612 | yes (nearest any: breaker, 2.1496, 0.1894, 4.9611) | no | no |
| 774.2 | MAIN | 28 | 12.9578731 | 77.6718002 | yes (nearest any: breaker, 1.7683, 0.122, 5.3685) | no | no |

### RULE-flagged offline detections NOT on a breaker tap (candidates for the missed breaker)

| t_s | lat | lon | band | km/h | hit_len_m | hf_frac | jolt_peak | class | on |
|---:|---:|---:|---|---:|---:|---:|---:|---|---|
| 151.3 | 12.9556225 | 77.6979976 | SLOW | 9 | 2.0629 | 0.0623 | 3.0413 | breaker | no tap |
| 205.1 | 12.9563689 | 77.6980542 | SLOW | 5 | 1.0285 | 0.0643 | 1.6018 | breaker | no tap |
| 249.1 | 12.9568044 | 77.697819 | SLOW | 8 | 1.349 | 0.2159 | 2.0809 | breaker | no tap |
| 348.6 | 12.9560353 | 77.6932451 | MAIN | 24 | 1.5934 | 0.1951 | 2.0031 | breaker | no tap |
| 364.3 | 12.9558384 | 77.6922395 | MID | 15 | 1.5542 | 0.126 | 1.8901 | breaker | pothole |
| 506.5 | 12.9550847 | 77.6878536 | MAIN | 25 | 1.5589 | 0.1681 | 2.5871 | breaker | pothole |
| 523.2 | 12.9549266 | 77.68656 | MAIN | 36 | 1.7341 | 0.1755 | 2.1263 | breaker | no tap |
| 707.5 | 12.9561429 | 77.6764304 | MAIN | 39 | 1.1273 | 0.1595 | 1.9986 | breaker | no tap |
| 709.1 | 12.9562171 | 77.6762855 | MAIN | 39 | 1.8144 | 0.2339 | 1.5881 | breaker | no tap |
| 766.7 | 12.9578118 | 77.6723694 | MAIN | 37 | 1.5192 | 0.1452 | 2.0216 | breaker | no tap |
| 803.1 | 12.9580275 | 77.6696254 | MAIN | 35 | 1.2179 | 0.1439 | 1.5791 | breaker | no tap |
| 822.3 | 12.9580933 | 77.6679345 | MAIN | 33 | 1.8452 | 0.2014 | 3.7378 | breaker | no tap |

## bus (tuned on, reference): `01MA4MR9ZJW8WVYA7GN37P348P`

car/seat, 20.63 min, 3.639 km (API); 7 breaker taps, 10 pothole taps, 66 offline detections, 111 live events.

### Time and distance per band (track, 30 s median speed context)

| band | minutes | km |
|---|---:|---:|
| MAIN | 5.3 | 2.52 |
| MID | 1.4 | 0.43 |
| SLOW | 9.1 | 0.69 |
| UNKNOWN | 0.0 | 0.00 |

### Breaker taps and flags per band

| band | breaker taps | with any offline event | caught RULE offline | caught class=breaker | with any live event | caught RULE live | caught notable live | RULE offline flags | false: on pothole tap | false: on no tap | RULE live flags | false: on pothole | false: on no tap |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MAIN | 3 | 3 | 3 | 1 | 3 | 3 | 0 | 3 | 0 | 0 | 3 | 0 | 0 |
| MID | 2 | 2 | 2 | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 2 | 0 | 0 |
| SLOW | 2 | 1 | 1 | 1 | 1 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 0 |
| UNKNOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| ALL | 7 | 6 | 6 | 4 | 6 | 5 | 0 | 7 | 1 | 0 | 5 | 0 | 0 |

Other flag sets, ALL bands (flags / on breaker / on pothole / on no tap): off_cls 7/4/1/2; live_notable 0/0/0/0; live_kind 0/0/0/0

### Breaker taps, one by one

| t_s | band | km/h | lat | lon | offline RULE event (len, hf, peak) | live RULE | notable |
|---:|---|---:|---:|---:|---|---|---|
| 519.4 | MID | 17 | 12.9550513 | 77.6878371 | yes (nearest any: breaker, 1.9112, 0.0595, 4.6137) | yes | no |
| 569.4 | MAIN | 22 | 12.9546549 | 77.6840426 | yes (nearest any: rough_stretch, 2.2158, 0.0345, 7.4869) | yes | no |
| 704.3 | MAIN | 23 | 12.9545701 | 77.6797219 | yes (nearest any: rough_stretch, 1.4266, 0.1495, 4.2242) | yes | no |
| 731.6 | MAIN | 30 | 12.955383 | 77.6779771 | yes (nearest any: breaker, 2.513, 0.0294, 7.5143) | yes | no |
| 795.0 | SLOW | 6 | 12.9567536 | 77.6752222 | no (no event) | no | no |
| 993.5 | SLOW | 13 | 12.9570593 | 77.6745918 | yes (nearest any: breaker, 1.7106, 0.0595, 2.6927) | no | no |
| 1042.4 | MID | 17 | 12.957913 | 77.671726 | yes (nearest any: breaker, 1.9519, 0.0372, 3.0096) | yes | no |

### RULE-flagged offline detections NOT on a breaker tap (candidates for the missed breaker)

| t_s | lat | lon | band | km/h | hit_len_m | hf_frac | jolt_peak | class | on |
|---:|---:|---:|---|---:|---:|---:|---:|---|---|
| 449.2 | 12.9554152 | 77.6900862 | SLOW | 11 | 1.0431 | 0.1821 | 1.6204 | breaker | pothole |
