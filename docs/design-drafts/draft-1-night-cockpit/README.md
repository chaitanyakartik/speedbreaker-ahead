# Draft 1: Night Cockpit

The app looks like a car's instrument cluster at night. A near-black monochrome map, calm hairline chrome and one big speed numeral.
Colour appears only where it means something. Each hazard type has its own hue and a soft glow, so you can read it at a glance in a moving car.
The crash screen is the one place that breaks the calm: it fills the whole screen with red.

Open it with `python3 -m http.server 44041 --directory .` and go to `/#live`, `/#survey` or `/#crash`. Add `?still` to freeze the timers and blinking.
Screenshots: `shot-live.png`, `shot-survey.png`, `shot-crash.png` (390x844 @2x). All data is mock. No app code is used.

## Palette (OKLCH; every colour has one meaning)
| Token | Value | Meaning |
|---|---|---|
| `--bg` | `#07080a` | instrument black |
| `--panel` | `oklch(.175 .006 260)` | control surfaces |
| `--hair` / `--hair-2` | white 11% / 20% | hairlines, tick rails |
| `--ink` / `--ink-2` / `--ink-3` | `oklch(.965 …)` / `.79` / `.66` | primary / secondary / tertiary text (ink-2 10.8:1, ink-3 6.7:1 on bg; 6.1:1 on panel) |
| `--breaker` | `oklch(.83 .155 76)` warm amber | speed breaker, small bumps |
| `--pothole` | `oklch(.70 .21 308)` violet-magenta | pothole |
| `--bad` | `oklch(.71 .18 18)` rose | bad road / rough stretch |
| `--good` | `oklch(.85 .13 168)` mint | good road stretch, survey mode tag |
| `--you` | `oklch(.93 .045 222)` ice | you: puck, driven trace, GPS/sensor, speed rail, Speak on |
| `--rec` | `oklch(.65 .22 27)` red | recording dot, stop |
| `--crash` | `oklch(.43 .17 27)` deep red | crash overlay field (white text on its brightest centre 5.4:1) |

Contrast ratios computed with WCAG 2 luminance from the OKLCH values (sRGB-clipped).

Map: OpenStreetMap standard raster tiles, desaturated and inverted in MapLibre (`raster-brightness-min .5 > max 0`), heading-up, pitched 36°.
CARTO dark raster was tried first, but its tiles came back "API KEY REQUIRED" from this machine.

## Type
- **Sofia Sans Extra Condensed** (300–500): numerals only (speed 176px/300, countdown 210px, counts, timers), with `tabular-nums` throughout.
- **Sofia Sans Condensed** (500–800): all UI text. The labels are 19–24px bold so they read at arm's length. Small caps labels use +.16–.22em tracking.
- One family, two widths, self-hosted woff2 (`fonts/`).

## Icon language
- **Road-profile glyphs.** Each hazard is drawn as the side view of the road surface: a hump rising off the baseline is a breaker, a dip below it is a pothole.
  A small hump is a bump, a zigzag is a rough stretch, and two flat lines are good road. Every glyph uses one 1.75 stroke on a 24 grid with round caps (`icons.js`).
- **Severity is shape, never hue.** Three short ticks under the glyph, with the filled count equal to the severity. The disc also grows with severity on the map.
- **On the map:** each breaker is an amber bar across the road. Potholes are violet rings, and their radius grows with severity. Bumps are small amber dots, and a rough stretch is a dashed rose segment.
  Upright glyph discs float above the hazards still ahead. Passed hazards keep only their dimmed road mark.
- **Survey map:** the passenger's taps are hollow dashed rings beside the road. Detector marks are filled discs on the road.

## Credits
Map data © OpenStreetMap contributors (ODbL); tiles from tile.openstreetmap.org. MapLibre GL JS 6.22 (BSD-3), vendored in `vendor/`. Sofia Sans by Lettersoup (SIL OFL 1.1).
Kasturba Road geometry from OpenStreetMap via Overpass (`road.js`).
