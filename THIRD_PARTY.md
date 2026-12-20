# Third-party code, data and assets

Licences were taken from each package's own metadata when added (re-read at the project's page before submitting;
STACK-LOCAL §13).

## Code: web (`web/package.json`)
| package | licence | use |
|---|---|---|
| Preact | MIT | UI |
| MapLibre GL JS | BSD-3-Clause | the Map page, LiveMap |
| fflate | MIT | zipping an exported drive on the phone |
| Vite, @preact/preset-vite | MIT | build |
| TypeScript | Apache-2.0 | build |
| Vitest | MIT | tests |

## Fonts (`web/public/fonts/`, self-hosted; see `LICENSES.md` there)
| font | licence | use |
|---|---|---|
| Sofia Sans Condensed, Sofia Sans Extra Condensed (Lettersoup) | SIL OFL 1.1 | the `cockpit` theme |
| Baloo 2 (Ek Type) | SIL OFL 1.1 | the `vivid` theme |
| Overpass | SIL OFL 1.1 | the `sign` theme |

## Code: Python (`pyproject.toml`)
| package | licence | use |
|---|---|---|
| numpy | BSD-3-Clause | detector |
| scipy | BSD-3-Clause | filters |
| FastAPI | MIT | local API shell |
| uvicorn | BSD-3-Clause | local API server |
| pandas | BSD-3-Clause | eval tools (laptop only) |
| pyarrow | Apache-2.0 | eval tools (laptop only) |
| pytest | MIT | tests |
| hypothesis | MPL-2.0 | tests |
| httpx | BSD-3-Clause | API tests |
| aws-cdk-lib, constructs | Apache-2.0 | `infra/` (synth only so far) |
| aws-cdk (CLI, npm, in `infra/`) | Apache-2.0 | `cdk synth` |
| boto3, botocore | Apache-2.0 (package metadata, checked 2026-12-18) | AWS adapters and the owner-run AWS tools (`aws` extra); the Lambda runtime provides its own copy |
| moto | Apache-2.0 (package metadata, checked 2026-12-18) | tests: in-process mocks of S3, DynamoDB, Step Functions, SSM (no real AWS) |

## Map data
- OpenStreetMap tile server (Tier 1 base map): data © OpenStreetMap contributors, ODbL. The attribution is shown on the
  map at all times. Use is subject to the OSM tile usage policy (UNVERIFIED: re-read before any public deploy).

## Icons and audio
- The app icon (`web/public/icon.svg`) and map glyphs: made by us.
- Placeholder voice: the browser's own speech synthesis, until the Amazon Polly clips are rendered (`make clips-polly`).

## Standards, methods and statistics
- IRC:99-2018 Tables 3.1 and 3.2: cited as the basis of the comfort line J* = 3.0 m/s² (SPEC §11.3). Not redistributed.

## Sounds (made by us)
- `web/public/audio/beep.wav` (880 Hz, 80 ms), `tick.wav` (440 Hz, soft) and `chime.wav` (two-note chime): synthesised
  by us with `tools/gen_audio.py` (numpy + the Python standard library `wave` module). No third-party audio. Regenerating
  them reproduces the committed bytes (`tests/unit/test_gen_audio.py`).
- Fallback voice pack (only if Polly is blocked): `tools/clips_local.py` renders the clips on the owner's Mac with the
  macOS `say` voice and `afconvert`; the manifest says `"engine": "macos-say"` and the app labels it "local voice". Not
  for the video (SPEC §7.6).
