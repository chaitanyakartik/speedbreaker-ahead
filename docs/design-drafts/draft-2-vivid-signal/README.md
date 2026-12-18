# Draft 2 · Vivid Signal

**Direction.** The road at night is a deep indigo field, and every hazard is a bright, chunky, colour-coded token you can read from the corner of your eye.
It feels like a colourful consumer transit app (Citymapper, Waze): soft glass sheets, big rounded type, springy little pops when something is found.
Colour always means a class (yellow = breaker, coral = pothole, teal = bump, lilac = rough road, blue = you), never decoration.

Open: `python3 -m http.server 44042 --directory docs/design-drafts/draft-2-vivid-signal`, then `http://localhost:44042/#live`, `#survey` or `#crash`.
At phone width (≤500 px) you get the bare screen. On a desktop it sits in a phone frame with a switcher.
Screenshots (390x844 @2x): `shot-live.png`, `shot-survey.png`, `shot-crash.png`. **All data is illustrative.**

## Palette tokens
| Token | Hex | Role |
|---|---|---|
| `--night` | `#0d1142` | app + map ground (deep indigo) |
| `--night-2` / `--night-3` | `#171c5e` / `#232a7a` | raised surfaces, off-state buttons |
| `--glass` | `rgba(23,28,94,.74)` + 20px blur | status bar, bottom sheet over the map |
| `--ink` | `#0b0e33` | text and icons on every bright fill |
| `--text` / `--text-2` | `#f4f5ff` / `#b9bdf0` | primary / secondary text (tinted indigo, never grey) |
| `--breaker` | `#ffc72c` sunflower | speed breaker |
| `--pothole` | `#ff5a5f` hot coral | pothole; also Stop (the "danger" action) |
| `--bump` | `#23e0bd` teal | small bump; also Speak ON |
| `--rough` | `#b48cff` lilac | rough-road stretch (dashed band) |
| `--puck` | `#4aa8ff` signal blue | your position, trail, stage chip |
| `--good` / `--bad` | `#5be37d` / `#ff8a3d` | survey stretch labels |
| `--alarm` | `#ff2d4b` (crash field `#e8213f`) | recording dot, crash screen |

## Type tokens
One family: **Baloo 2** (Ek Type, OFL), self-hosted variable woff2, weights 500-800. Tabular numerals everywhere.
Speed 96/800 · crash countdown 150/800 · screen titles 24-50/800 · button labels 19-23/800 · meta 13-16/600.

## Icon language
Chunky geometric tokens drawn on a 40-unit grid, solid fills with round caps, one ink colour (SVG sprite in `index.html`).
Shape carries the class as well as colour (works for colour-blind drivers):
- **Speed breaker:** a fat hump on a road line, in a yellow rounded square (squircle).
- **Pothole:** a lumpy hole with two crack strokes, in a coral circle.
- **Bump:** a small teal dot with a soft ring (bumps are noise-level, so they stay small).
- **Rough road:** a dashed lilac band along the road, with a "Rough road" chip.
- **Severity:** the token gets bigger with severity (30 / 38 / 46 px), plus 1-3 filled pips under it.
- **Survey:** the passenger's taps are hollow (outlined) tokens; detector marks are filled. They sit side by side, so agreement is visible at a glance.

Motion: a single spring pop (`cubic-bezier(.34,1.56,.64,1)`) when a hazard is detected: the toast and the newest token. Nothing else moves. It respects `prefers-reduced-motion`.

## Notes and open issues
- Tiles: Stadia "Alidade Smooth Dark" @2x, drawn at 62% over the indigo ground. They need no key on localhost, but production needs a Stadia key or self-hosted tiles. CARTO `dark_all` now returns "API key required" tiles.
- The road geometry is real: Kasturba Road, Bengaluru, NE-bound, from OSM via Overpass (`road.json`).
- The impeccable detector still flags the deliberate bits of this direction: the inset bottom "lip" on the chunky buttons, the spring easing, and the dashed rough-road chip.
- Credits: MapLibre GL JS 6.22 (BSD-3, `vendor/`), Baloo 2 (SIL OFL), © OpenStreetMap contributors (ODbL), © OpenMapTiles, © Stadia Maps.
