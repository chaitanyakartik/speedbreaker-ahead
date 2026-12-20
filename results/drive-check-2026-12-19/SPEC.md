# Drive check 2026-12-19: does the breaker rule hold on new drives, on main roads?

Owner's ask: score the two new survey drives (car, phone on the seat, same phone): 01MA703T6NBNW06103XQEK87DT (16:43, 5.1 min)
and 01MA718YETNJ2XJTDP5GCSD9MW (17:03, 14 min); plus, for reference, the drive the rule was tuned on (bus, 01MA4MR9ZJW8WVYA7GN37P348P).
Calibrate for MAIN ROADS only: slow lanes ("gullies") are out of scope (nobody speeds there). The owner MISSED tapping one
major speed breaker (drive unknown), so one "false" breaker is likely real.

## Data (live API, read only)
- Token: `cat /private/tmp/claude-501/s/221624622069/scratchpad/tok` (Bearer). Base https://main.d1ffa2n9l81sv7.amplifyapp.com
- `GET /v1/drives/<id>` -> {drive, track: [[t_s, lat, lon, speed_kmh]...] (decimated), labels: [{t_s, type, lat, lon}],
  live_events: [{t_s, kind, grade, notable, lat, lon, hit_len_m, hf_frac}], detections: [{t_s, class, lat, lon, jolt_peak, hit_len_m, hf_frac}]}.
  t_s = seconds since drive start, same clock for all. Contract: docs/CONTRACTS.md §14. Save every raw response to the output folder.

## Definitions (use exactly these)
- Breaker taps = labels with type "breaker"; pothole taps = type "pothole". A tap is made AFTER the jolt.
- An event (detection or live event) MATCHES a tap when tap_t - 4.0 <= event_t <= tap_t + 1.5. One-to-one, greedy in time order of taps
  (as tools/label_match.py does; read it).
- RULE (offline and live): breaker when hit_len_m >= 1.0 and hf_frac < 0.25 (hf null on a live event -> length test alone).
  Also report the detector's own class == "breaker" and, for live events, notable == true (what popped/spoke on the phone).
- Speed context of an event or tap = median track speed_kmh over [t-15 s, t+15 s] (ignore nulls). Bands: MAIN >= 20 km/h,
  MID 15-20, SLOW < 15, UNKNOWN if no speed. Also report each drive's minutes/km in each band (time-weighted from track).
- Per drive and per band: breaker taps; taps with any event; taps caught by RULE (offline) / RULE (live) / notable live;
  RULE flags total and RULE flags NOT on a breaker tap (false), split into "on a pothole tap" and "on no tap".
- List every RULE-flagged offline detection not on a breaker tap: t_s, lat, lon, band, speed, hit_len_m, hf_frac, jolt_peak
  (these are where the missed breaker may be).
