// Recorder -> import -> detect, end to end: does a known bump recorded by the REAL recorder code in Chromium come
// out of `detect` at the right time and place?
//
//   cd web && npx vite build && npx vite preview --port 8762 &
//   SBA_E2E_URL=http://127.0.0.1:8762 node e2e/pulse.spec.mjs                      # pulse: 3 min, 3 bumps
//   SBA_PULSE_MODE=soak SBA_E2E_URL=http://127.0.0.1:8762 node e2e/pulse.spec.mjs  # soak: 13 min, trim on
//
// Env:
//   SBA_E2E_URL      the running `vite preview` (default http://127.0.0.1:8762)
//   SBA_PULSE_MODE   pulse (default: start_on_route ON, ~3 min, bumps at 40/90/140 s of driving)
//                    soak  (start_on_route OFF so the 300 m privacy trim runs, ~13 min, a bump every 60 s from 20 s)
//   SBA_E2E_SECONDS  override the driving time
//   SBA_E2E_OUT      where to save the SIMULATED-marked zip (default <tmp>/sba-pulse-<mode>.sba.zip)
//   SBA_E2E_KEEP     1 keeps the temp data dir (raw-store, sqlite) for inspection
//   SBA_E2E_HEADED   1 to watch it
//
// Everything here is SYNTHETIC: a fake GPS driving a straight line at 25 km/h (coords incl. speed and heading through
// CDP Emulation.setGeolocationOverride), ~60 Hz devicemotion with gravity on a tilted axis (windscreen mount:
// mostly y, some z) plus noise, and at known times a body response to a hump along the gravity direction (a damped
// 1.8 Hz oscillation, ~4 m/s² peak, ~1.2 s long). The app exports provenance "real"; the copy that is imported is
// re-marked "simulated": true, provenance SIMULATED, source synthetic (CONTRACTS §1), into a throwaway SBA_DATA_DIR.
// No network, no AWS. It is a plumbing test of recorder + detector, not evidence about real roads.
import { createRequire } from 'node:module';
import { execFileSync, execSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
function loadPlaywright() {
  try { return require('playwright'); } catch { /* not local */ }
  const root = execSync('npm root -g').toString().trim();
  for (const p of [`${root}/playwright`, '/opt/node-tools/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (expected a global install)');
}
const { chromium } = loadPlaywright();
const { unzipSync, zipSync, gunzipSync, strFromU8, strToU8 } = require('fflate');

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const MODE = process.env.SBA_PULSE_MODE || 'pulse';
const SOAK = MODE === 'soak';
const URL_BASE = process.env.SBA_E2E_URL || 'http://127.0.0.1:8762';
const SECONDS = Number(process.env.SBA_E2E_SECONDS || (SOAK ? 780 : 180));
const OUT = process.env.SBA_E2E_OUT || `${tmpdir()}/sba-pulse-${MODE}.sba.zip`;
const HEADED = process.env.SBA_E2E_HEADED === '1';
const KEEP = process.env.SBA_E2E_KEEP === '1';
// Seconds after the car starts moving at which a hump is driven over.
const PULSE_AT = SOAK
  ? Array.from({ length: Math.floor((SECONDS - 20) / 60) + 1 }, (_, k) => 20 + 60 * k).filter((s) => s < SECONDS - 5)
  : [40, 90, 140].filter((s) => s < SECONDS - 5);

const START = { latitude: 12.9716, longitude: 77.5946 };
const V_MPS = 25 / 3.6;
const HEADING_DEG = 60; // ENE, so both lat and lon move
const TILT_DEG = 25; // windscreen mount: gravity mostly on y, some on z
const TRIM_M = 300;
const R = 6371008.8;
const TOL_S = 2, TOL_M = 20;
const HAZARD = new Set(['breaker', 'bump_unknown']);

const fails = [];
const check = (ok, msg) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`); if (!ok) fails.push(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const RAW_DIR = mkdtempSync(`${tmpdir()}/sba-pulse-raw-`);
const DATA_DIR = mkdtempSync(`${tmpdir()}/sba-pulse-data-`);

/** Position s metres along the straight route from START. */
function along(s) {
  const h = (HEADING_DEG * Math.PI) / 180;
  const dn = s * Math.cos(h), de = s * Math.sin(h);
  return {
    latitude: START.latitude + (dn / R) * (180 / Math.PI),
    longitude: START.longitude + (de / (R * Math.cos((START.latitude * Math.PI) / 180))) * (180 / Math.PI),
  };
}
function haversineM(a, b) {
  const r = Math.PI / 180;
  const dLat = (b.latitude - a.latitude) * r, dLon = (b.longitude - a.longitude) * r;
  const q = Math.sin(dLat / 2) ** 2 + Math.cos(a.latitude * r) * Math.cos(b.latitude * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(q));
}

/** Save the download untouched for the asserts, and a SIMULATED-marked copy at `out` for the import. */
async function saveMarked(download, out) {
  const raw = `${RAW_DIR}/${download.suggestedFilename()}`;
  await download.saveAs(raw);
  const files = unzipSync(new Uint8Array(readFileSync(raw)));
  const d = JSON.parse(strFromU8(files['drive.json']));
  const marked = { ...d, simulated: true, provenance: 'SIMULATED', source: 'synthetic' };
  const out2 = {};
  for (const [n, b] of Object.entries(files)) out2[n] = n === 'drive.json' ? [strToU8(JSON.stringify(marked)), { level: 6 }] : [b, { level: 0 }];
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, zipSync(out2));
  return raw;
}

function py(args) {
  const env = {
    ...process.env, SBA_DATA_DIR: DATA_DIR, SBA_SQLITE_PATH: `${DATA_DIR}/sba.db`, SBA_WORKFLOW_SYNC: '1',
    SBA_STORAGE: 'local', SBA_STORE: 'sqlite', SBA_WORKFLOW: 'inproc',
  };
  for (const k of Object.keys(env)) if (k.startsWith('AWS_')) delete env[k];
  return execFileSync('uv', ['run', '--python', '3.12', 'python', ...args], { cwd: REPO, env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
}

const browser = await chromium.launch({ headless: !HEADED });
const context = await browser.newContext({
  viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true,
  geolocation: { ...START, accuracy: 5 }, permissions: ['geolocation'], acceptDownloads: true,
});
const page = await context.newPage();
page.on('dialog', (d) => d.accept());
page.on('pageerror', (e) => { console.log('PAGE ERROR', e.message); fails.push(`page error: ${e.message}`); });
page.on('console', (m) => { if (m.type() === 'error') console.log('console.error', m.text()); });
const cdp = await context.newCDPSession(page);
const gpsLog = []; // [epoch ms when set, lat, lon, speed]
async function setGps(pos, speed, heading) {
  // Playwright's setGeolocation has no speed/heading; CDP's override does.
  await cdp.send('Emulation.setGeolocationOverride', { ...pos, accuracy: 5, speed, ...(heading == null ? {} : { heading }) });
  gpsLog.push([Date.now(), pos.latitude, pos.longitude, speed]);
}

let pulses = [];
let driveId = null;
try {
  await page.goto(`${URL_BASE}/record`, { waitUntil: 'load' });
  await page.getByTestId('start').waitFor();
  await setGps(START, 0, null);

  // ~60 Hz devicemotion. Gravity along u = (0, cos tilt, sin tilt). A hump adds a vertical body acceleration a(t)
  // along u: a damped 1.8 Hz oscillation A e^(-t/tau) sin(2 pi f t), A = 6 (peak ~4 m/s² at ~0.14 s), 1.2 s long.
  // Sync-tap jolts (the start/stop prompts) are a few +-9 m/s² samples on z, as in record.spec.mjs.
  await page.evaluate((tiltDeg) => {
    const w = window;
    const th = (tiltDeg * Math.PI) / 180;
    const u = { x: 0, y: Math.cos(th), z: Math.sin(th) };
    w.__jolt = 0; w.__pulse = null; w.__pulses = [];
    w.__bump = () => { w.__pulse = performance.now(); w.__pulses.push({ epoch: Date.now(), mono: performance.now() }); };
    const mk = (ag, a, rr) => {
      try {
        return new DeviceMotionEvent('devicemotion', { accelerationIncludingGravity: ag, acceleration: a, rotationRate: rr, interval: 16 });
      } catch {
        const e = new Event('devicemotion');
        Object.defineProperties(e, { accelerationIncludingGravity: { value: ag }, acceleration: { value: a }, rotationRate: { value: rr }, interval: { value: 16 } });
        return e;
      }
    };
    w.__pump = setInterval(() => {
      const n = () => (Math.random() - 0.5) * 0.2;
      let b = 0;
      if (w.__pulse != null) {
        const t = (performance.now() - w.__pulse) / 1000;
        if (t > 1.2) w.__pulse = null;
        else b = 6 * Math.exp(-t / 0.35) * Math.sin(2 * Math.PI * 1.8 * t);
      }
      const j = w.__jolt > 0 ? (w.__jolt--, 9 * (w.__jolt % 2 ? 1 : -1)) : 0;
      const g = 9.81 + b;
      window.dispatchEvent(mk(
        { x: n(), y: g * u.y + n(), z: g * u.z + n() + j },
        { x: n(), y: b * u.y + n(), z: b * u.z + n() + j },
        { alpha: n(), beta: n(), gamma: n() }));
    }, 1000 / 60);
  }, TILT_DEG);
  const jolt = (n = 6) => page.evaluate((k) => { window.__jolt = k; }, n);

  if (!SOAK) await page.locator('.toggle input').check();
  await page.getByTestId('start').click();
  await page.getByTestId('dashcam-yes').click();
  await page.getByTestId('peak').waitFor();
  await sleep(300); await jolt(); await sleep(400); await jolt(); await sleep(500);
  await page.getByTestId('sync-done').click();
  driveId = (await page.locator('.record .mono').last().textContent()).trim();
  console.log(`  mode ${MODE}: drive ${driveId}, ${SECONDS} s at ${(V_MPS * 3.6).toFixed(0)} km/h, bumps at ${PULSE_AT.join(', ')} s`);
  await sleep(3000); // a few still seconds at the start (orientation, a parked start)

  const tMove = Date.now();
  const pending = [...PULSE_AT];
  let k = 0;
  while (Date.now() - tMove < SECONDS * 1000) {
    const el = (Date.now() - tMove) / 1000;
    await setGps(along(V_MPS * el), V_MPS, HEADING_DEG);
    if (pending.length && el >= pending[0]) {
      pending.shift();
      await page.evaluate(() => window.__bump());
    }
    if (++k % 60 === 0) {
      console.log(`  t=${Math.round(el)}s  ${await page.getByTestId('chip-chunks').textContent()}  ${await page.getByTestId('chip-samples').textContent()}  ${await page.getByTestId('chip-hz').textContent()}`);
    }
    // next tick at the next whole second of driving, or at the next bump if sooner
    const nextTick = tMove + (Math.floor(el) + 1) * 1000;
    const nextBump = pending.length ? tMove + pending[0] * 1000 : Infinity;
    await sleep(Math.max(0, Math.min(nextTick, nextBump) - Date.now()));
  }
  // Park: speed 0 for a few fixes before Stop.
  const sEnd = V_MPS * (Date.now() - tMove) / 1000;
  for (let q = 0; q < 3; q++) { await setGps(along(sEnd), 0, null); await sleep(1000); }

  const stop = page.getByTestId('stop');
  const box = await stop.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down(); await sleep(2300); await page.mouse.up();
  const tStopUp = Date.now();
  await page.getByTestId('sync-done').waitFor({ timeout: 5000 });
  await sleep(300); await jolt(); await sleep(400); await jolt(); await sleep(400);
  const tSyncDone = Date.now();
  await page.getByTestId('sync-done').click();
  await page.getByTestId('summary').waitFor({ timeout: 120_000 });
  const tSummary = Date.now();
  const tExport = Date.now();
  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 120_000 }),
    page.getByTestId('export').click(),
  ]);
  const RAW = await saveMarked(download, OUT);
  const tSaved = Date.now();
  pulses = await page.evaluate(() => window.__pulses);
  const zipBytes = statSync(RAW).size;
  console.log(`  Stop long-press release -> stop prompt done ${tSyncDone - tStopUp} ms (includes the scripted stop taps)`);
  console.log(`  stop prompt Done -> summary shown (finalise) ${tSummary - tSyncDone} ms`);
  console.log(`  Export click -> zip saved ${tSaved - tExport} ms`);
  console.log(`  TOTAL Stop long-press release -> zip saved ${tSaved - tStopUp} ms`);
  console.log(`  zip size ${zipBytes} bytes (${(zipBytes / 1024).toFixed(1)} KiB)`);

  // ---------- the zip ----------
  const files = unzipSync(new Uint8Array(readFileSync(RAW)));
  const drive = JSON.parse(strFromU8(files['drive.json']));
  check(drive.drive_id === driveId, `exported drive is the recorded one (${drive.drive_id})`);
  const chunkNames = Object.keys(files).filter((n) => n.startsWith('chunk-')).sort();
  check(chunkNames.every((n, i) => n === `chunk-${String(i).padStart(5, '0')}.json.gz`) && drive.n_chunks === chunkNames.length,
    `chunk seq continuous 0..${chunkNames.length - 1}, n_chunks ${drive.n_chunks}`);
  if (SOAK) check(chunkNames.length >= 13 && chunkNames.length <= 14, `13-14 chunks for a ~13 min drive (${chunkNames.length})`);
  let nImu = 0, nGps = 0, nNull = 0, nSpeed = 0, nHead = 0, lastT = -Infinity, mono = true;
  for (const [i, n] of chunkNames.entries()) {
    const ch = JSON.parse(strFromU8(gunzipSync(files[n])));
    if (ch.seq !== i) check(false, `${n} header seq ${ch.seq}`);
    for (const t of ch.imu.t_mono_ms) { if (!(t > lastT)) mono = false; lastT = t; }
    nImu += ch.imu.t_mono_ms.length; nGps += ch.gps.t_epoch_ms.length;
    nNull += ch.gps.lat.filter((v) => v == null).length;
    nSpeed += ch.gps.speed_mps.filter((v) => v != null).length;
    nHead += ch.gps.heading_deg.filter((v) => v != null).length;
  }
  check(mono, 'imu t_mono_ms strictly increasing');
  console.log(`  imu samples ${nImu} (${drive.imu_rate_hz_measured} Hz), GPS fixes ${nGps}, with speed ${nSpeed}, with heading ${nHead}, lat nulled ${nNull}`);
  check(nSpeed > nGps / 2 && nHead > nGps / 2, 'GPS coords.speed and coords.heading reached the chunks');
  console.log(`  IMU clock used by the recorder: ${drive.client_log.filter((l) => l.type === 'imu_clock').map((l) => l.source).join(', ') || 'not logged'}`);
  check(drive.privacy_trim_m === (SOAK ? TRIM_M : 0), `privacy_trim_m ${drive.privacy_trim_m}`);
  if (SOAK) check(nNull > 0, `privacy trim nulled ${nNull} fixes`); else check(nNull === 0, 'no fix trimmed (start on route)');
  check(pulses.length === PULSE_AT.length, `${pulses.length} bumps injected`);

  // ---------- import + process in a throwaway store ----------
  console.log(py(['tools/import_drive.py', OUT]).trim().replace(/^/gm, '  import: '));
  let procOut = '';
  try { procOut = py(['-m', 'sba.pipeline.cli', 'process', driveId]); } catch (e) { procOut = `${e.stdout}\n${e.stderr}`; }
  console.log(procOut.trim().replace(/^/gm, '  process: '));
  check(/: SUCCEEDED/.test(procOut), 'pipeline SUCCEEDED');
  const detPath = `${DATA_DIR}/raw-store/derived/${driveId}/detections.json`;
  check(existsSync(detPath), `detections.json written (${detPath})`);
  const dets = existsSync(detPath) ? JSON.parse(readFileSync(detPath, 'utf8')) : [];
  console.log(`  detections: ${dets.length}`);
  for (const d of dets) {
    console.log(`    ${d.class.padEnd(13)} t=${d.t_ms} (${((d.t_ms - tMove) / 1000).toFixed(2)} s of driving) lat=${d.lat} lon=${d.lon} gps_ok=${d.gps_ok} v=${d.speed_mps} jolt_peak=${d.features?.jolt_peak} hit_len=${d.features?.hit_len_m} hf=${d.features?.hf_frac} flags=${d.flags.join('|')}`);
  }

  // ---------- each bump against the detections ----------
  let matched = 0, matchedOutside = 0, outside = 0;
  const used = new Set();
  for (const p of pulses) {
    const s = V_MPS * (p.epoch - tMove) / 1000;
    const truth = along(s);
    const dEnd = sEnd - s;
    const inTrim = SOAK && (s <= TRIM_M || dEnd <= TRIM_M);
    if (!inTrim) outside++;
    const cand = dets.filter((d) => HAZARD.has(d.class) && Math.abs(d.t_ms - p.epoch) <= TOL_S * 1000);
    const best = cand.sort((a, b) => Math.abs(a.t_ms - p.epoch) - Math.abs(b.t_ms - p.epoch))[0];
    const distM = best && best.lat != null ? haversineM(truth, { latitude: best.lat, longitude: best.lon }) : null;
    const where = `${s.toFixed(0)} m from start, ${dEnd.toFixed(0)} m from end${inTrim ? ', INSIDE the privacy trim' : ''}`;
    if (!best) { console.log(`  bump @${((p.epoch - tMove) / 1000).toFixed(1)} s (${where}): NO detection within ${TOL_S} s`); }
    else {
      used.add(best.det_id);
      console.log(`  bump @${((p.epoch - tMove) / 1000).toFixed(1)} s (${where}): ${best.class} dt=${best.t_ms - p.epoch} ms, ` +
        `dist=${distM == null ? 'no position' : distM.toFixed(1) + ' m'}, gps_ok=${best.gps_ok}`);
    }
    const ok = best && distM != null && distM <= TOL_M && best.gps_ok;
    if (ok) { matched++; if (!inTrim) matchedOutside++; }
    if (!inTrim) check(!!ok, `bump at ${((p.epoch - tMove) / 1000).toFixed(1)} s: hazard-class detection within ${TOL_S} s and ${TOL_M} m, gps_ok`);
  }
  const extra = dets.filter((d) => !used.has(d.det_id));
  console.log(`  bumps ${pulses.length} (outside trim ${outside}), matched ${matched}, matched outside trim ${matchedOutside}, unmatched detections ${extra.length}`);
  const nOk = dets.filter((d) => HAZARD.has(d.class) && d.gps_ok).length;
  const hits = Number((procOut.match(/hits: (\d+)/) || [])[1]);
  console.log(`  merge hits ${hits} vs hazard-class gps_ok detections ${nOk} (only gps_ok detections may become hazards)`);
  check(hits === nOk, `merge used only gps_ok detections (hits ${hits} = ${nOk})`);
  for (const d of extra) console.log(`    unmatched: ${d.class} at ${((d.t_ms - tMove) / 1000).toFixed(2)} s of driving, gps_ok=${d.gps_ok}, lat=${d.lat}`);
  if (!SOAK) check(matched >= 3, `>= 3 bumps detected in place (${matched})`);
} catch (e) {
  fails.push(String(e?.stack ?? e));
  console.log('ERROR', e);
  try { await page.screenshot({ path: `${tmpdir()}/sba-pulse-fail.png`, fullPage: true }); console.log(`screenshot ${tmpdir()}/sba-pulse-fail.png`); } catch { /* */ }
} finally {
  await browser.close();
  rmSync(RAW_DIR, { recursive: true, force: true });
  if (KEEP) console.log(`  data dir kept: ${DATA_DIR}`); else rmSync(DATA_DIR, { recursive: true, force: true });
}

if (fails.length) {
  console.log(`\n${fails.length} FAILED`);
  process.exit(1);
}
console.log(`\nALL PASS (${MODE}). SIMULATED-marked zip saved to ${OUT}`);
