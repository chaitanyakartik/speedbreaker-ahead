# Draft 3 · Road Sign

**Direction.** The app talks in the IRC road signs every Indian driver already reads at speed: hazards are warning triangles,
speed is a speed-limit disc, Stop is an octagon, and a crash turns the screen into a red danger board.
Hi-vis kerb yellow on black means "look now"; colour always means something; the map is dimmed so the signs stay brightest at night.

Open `index.html` through any static server (`python3 -m http.server 44043 --directory .`), then go to `#live`, `#survey` or `#crash`. Add
`?still` to freeze motion. Screenshots: `shot-live.png`, `shot-survey.png`, `shot-crash.png` (390x844 @2x).
All data is **mock** (made-up hazards, speeds, counts, times). No app code is used.

## Palette tokens (css/style.css `:root`)
| Token | Hex | Meaning |
|---|---|---|
| `--sign-red` | `#D21F26` | warning-sign border, Stop, the speed disc ring |
| `--crash-red` | `#C8102E` | crash screen background |
| `--sign-white` | `#FFFFFF` | sign background, label pad buttons |
| `--sign-black` | `#121212` | pictograms, status bar, plates |
| `--kerb-yellow` | `#FFC700` | hi-vis: the toast plate, severity bars, rough road, bump studs, passenger taps |
| `--info-blue` | `#0A5BB4` | informatory: you (puck), Speak, Undo |
| `--hwy-green` / `-hi` | `#00703C` / `#00A859` | highway green: Good road, I'm OK |
| `--asphalt` / `-2` | `#1B1D21` / `#2A2D33` | label pad background, off toggles |

Plates use a sign-style inset white border (`inset 0 0 0 3px <fill>, inset 0 0 0 5px #fff`), corner radius 10 px.

## Type
- **Overpass** (Google Fonts, SIL OFL 1.1; it descends from the US highway-sign face Highway Gothic), self-hosted variable woff2, weights 600 to 900.
- Display 900: speed 58 px, countdown 136 px, "Crash detected" 44 px in caps. Labels are 900 at 19 to 23 px; secondary text is 600 to 700 at 12 to 16 px.
- Every number uses tabular lining figures (`.num`). Separators are drawn dots (`.sep`), not glyphs.

## Icon language (js/icons.js; all hand-drawn SVG, no emoji or unicode)
- **Detector mark**: a filled warning triangle (white field, thick red border, black pictogram). Hump = speed breaker, pit in the road line = pothole, wave = rough road.
- **Passenger tap** (Survey): a hollow triangle (yellow outline on black, no white field). On the map, taps sit left of the road and detector marks sit right of it.
- **Severity**: a black plate under each sign with 1 to 3 yellow bars, on the app's real grade scale (grade 1/2/3 = slow to 25/15/10). Bigger grades also get bigger signs. A `?` badge means "possible" (`pothole?`).
- **Small bump**: a yellow road stud with a black ring. **Rough stretch**: a black-and-yellow kerb-paint line along the road, plus a length tag.
- **You**: a blue informatory puck with a heading arrow, a heading cone and an accuracy halo. The map is rotated so the road ahead points up.
- **Stop**: an octagon. **Crash**: a danger triangle with `!`, between yellow/black chevron bands.

Motion intent. Built in the mock: the toast drops in from the status bar (ease-out), a yellow ring pings around the
just-detected sign (it loops in the mock; in the app it would run for a few seconds), and the REC dot blinks. Intended but not built
(the mock is static): the countdown ring empties second by second, and hold-to-stop fills the red plate from left to right over 2 s.

## Credits
Map data © OpenStreetMap contributors (ODbL), tiles from tile.openstreetmap.org, shown dimmed. The road geometry is MG Road, Bengaluru, from OSM.
CARTO raster basemaps now return "API key required" tiles, so this draft uses OSM like the real app. MapLibre GL JS 6.22
(BSD-3-Clause, `vendor/`). Overpass font (SIL OFL 1.1, `fonts/`).
