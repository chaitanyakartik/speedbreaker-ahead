// Flat-road calibration + live bump feed, end to end in headless Chromium (no phone, synthetic sensors):
//   calibrate on a flat road -> keep -> record -> 3 humps -> the LIVE feed shows 3 events -> export -> import ->
//   `make process` -> the exported drive carries the calibration marker + live_event log entries, and the offline
//   detector (the detector of record) is compared with the live one.
//
//   cd web && npx vite build && npx vite preview --port 8762 &
//   SBA_E2E_URL=http://127.0.0.1:8762 node e2e/live.spec.mjs
//
// Env:
//   SBA_E2E_URL         the running `vite preview` (default http://127.0.0.1:8762)
//   SBA_E2E_OUT         where to save the SIMULATED-marked zip (default <tmp>/sba-live.sba.zip)
//   SBA_E2E_SHOTS       folder for shot-cal-result.png and shot-live.png (default <tmp>)
//   SBA_E2E_KEEP        1 keeps the temp data dir (raw-store, sqlite) for inspection
//   SBA_E2E_HEADED      1 to watch it
//   SBA_PLAYWRIGHT_DIR  a node_modules folder holding playwright / playwright-core (fallback when it is not installed)
//   SBA_E2E_CHROME      1 forces the system Google Chrome (channel "chrome") instead of Playwright's Chromium
//
// Everything here is SYNTHETIC (same rig as pulse.spec.mjs): a fake GPS on a straight line (speed + heading through CDP
// Emulation.setGeolocationOverride), ~60 Hz devicemotion with gravity on a tilted axis plus Gaussian noise on the
// vertical (flat road, sigma ~0.15 m/s²), and humps = the same damped 1.8 Hz oscillation as pulse.spec.mjs (~4 m/s²
// peak, ~1.2 s long). The app exports provenance "real"; the copy that is imported is re-marked "simulated": true,
// provenance SIMULATED, source synthetic (CONTRACTS §1), into a throwaway SBA_DATA_DIR. No network, no AWS. It is a
// plumbing test of calibration + live feed + recorder + detector, not evidence about real roads.
import { createRequire } from 'node:module';
import { execFileSync, execSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
function loadPlaywright() {
  const tries = [];
  for (const name of ['playwright', 'playwright-core']) {
    tries.push(name);
    if (process.env.SBA_PLAYWRIGHT_DIR) tries.push(`${process.env.SBA_PLAYWRIGHT_DIR}/${name}`);
  }
  try {
    const root = execSync('npm root -g', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
    tries.push(`${root}/playwright`, `${root}/playwright-core`);
  } catch { /* no npm */ }
  tries.push('/opt/node-tools/node_modules/playwright');
  for (const p of tries) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (install it, or set SBA_PLAYWRIGHT_DIR to a node_modules that has playwright-core)');
}
const { chromium } = loadPlaywright();
const { unzipSync, zipSync, gunzipSync, strFromU8, strToU8 } = require('fflate');

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const URL_BASE = process.env.SBA_E2E_URL || 'http://127.0.0.1:8762';
const OUT = process.env.SBA_E2E_OUT || `${tmpdir()}/sba-live.sba.zip`;
const SHOTS = process.env.SBA_E2E_SHOTS || tmpdir();
const HEADED = process.env.SBA_E2E_HEADED === '1';
const KEEP = process.env.SBA_E2E_KEEP === '1';

const START = { latitude: 12.9716, longitude: 77.5946 };
const HEADING_DEG = 60;
const TILT_DEG = 25; // windscreen mount: gravity mostly on y, some on z
const R = 6371008.8;
const CAL_KMH = 25, DRIVE_KMH = 20;
const FLAT_SIGMA = 0.15; // m/s², vertical
const HUMPS = 3, HUMP_GAP_S = 8, LEAD_S = 10, TAIL_S = 5;

const fails = [];
const check = (ok, msg) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`); if (!ok) fails.push(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const RAW_DIR = mkdtempSync(`${tmpdir()}/sba-live-raw-`);
const DATA_DIR = mkdtempSync(`${tmpdir()}/sba-live-data-`);
mkdirSync(SHOTS, { recursive: true });

/** Position s metres along the straight route from START. */
function along(s) {
  const h = (HEADING_DEG * Math.PI) / 180;
  const dn = s * Math.cos(h), de = s * Math.sin(h);
  return {
    latitude: START.latitude + (dn / R) * (180 / Math.PI),
    longitude: START.longitude + (de / (R * Math.cos((START.latitude * Math.PI) / 180))) * (180 / Math.PI),
  };
}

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

/** `make <target>` against the throwaway store (the Makefile keeps an exported SBA_DATA_DIR; .env is never edited). */
function make(args) {
  const env = {
    ...process.env, SBA_DATA_DIR: DATA_DIR, SBA_SQLITE_PATH: `${DATA_DIR}/sba.db`, SBA_WORKFLOW_SYNC: '1',
    SBA_STORAGE: 'local', SBA_STORE: 'sqlite', SBA_WORKFLOW: 'inproc',
  };
  for (const k of Object.keys(env)) if (k.startsWith('AWS_')) delete env[k];
  return execFileSync('make', ['-C', REPO, ...args], { env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
}

let browser;
try { browser = await chromium.launch({ headless: !HEADED, ...(process.env.SBA_E2E_CHROME === '1' ? { channel: 'chrome' } : {}) }); } catch (e) {
  console.log(`playwright's own Chromium did not launch (${String(e.message).split('\n')[0]}); trying system Chrome`);
  browser = await chromium.launch({ headless: !HEADED, channel: 'chrome' });
}
const context = await browser.newContext({
  viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true,
  geolocation: { ...START, accuracy: 5 }, permissions: ['geolocation'], acceptDownloads: true,
});
// iOS-style permission gate: DeviceMotionEvent.requestPermission() exists and resolves 'granted' (counted).
await context.addInitScript(() => {
  window.__permCalls = 0;
  if (typeof DeviceMotionEvent !== 'undefined') {
    DeviceMotionEvent.requestPermission = async () => { window.__permCalls++; return 'granted'; };
  }
});
const page = await context.newPage();
page.on('dialog', (d) => d.accept());
page.on('pageerror', (e) => { console.log('PAGE ERROR', e.message); fails.push(`page error: ${e.message}`); });
const consoleErrors = [];
page.on('console', (m) => { if (m.type() === 'error') { consoleErrors.push(m.text()); console.log('console.error', m.text()); } });
const cdp = await context.newCDPSession(page);
async function setGps(pos, speedMps, heading) {
  await cdp.send('Emulation.setGeolocationOverride', { ...pos, accuracy: 5, speed: speedMps, ...(heading == null ? {} : { heading }) });
}

/** Drive `seconds` at `kmh` along the route (one fix a second); bumps at the given seconds. Returns distance covered. */
let routeS = 0;
const bumpEpochs = [];
async function driveFor(seconds, kmh, bumpAt = []) {
  const v = kmh / 3.6;
  const t0 = Date.now();
  const pending = [...bumpAt];
  let lastEl = 0;
  while (true) {
    const el = (Date.now() - t0) / 1000;
    if (el >= seconds) break;
    routeS += v * (el - lastEl); lastEl = el;
    await setGps(along(routeS), v, HEADING_DEG);
    if (pending.length && el >= pending[0]) { pending.shift(); bumpEpochs.push(Date.now()); await page.evaluate(() => window.__bump()); }
    const nextTick = t0 + (Math.floor(el) + 1) * 1000;
    const nextBump = pending.length ? t0 + pending[0] * 1000 : Infinity;
    await sleep(Math.max(5, Math.min(nextTick, nextBump, t0 + seconds * 1000) - Date.now()));
  }
  routeS += v * (seconds - lastEl);
}
async function parkGps() { for (let q = 0; q < 2; q++) { await setGps(along(routeS), 0, null); await sleep(600); } }

let driveId = null;
let calInfo = {};
let liveInfo = {};
let offlineInfo = {};
try {
  await page.goto(`${URL_BASE}/record`, { waitUntil: 'load' });
  await page.getByTestId('start').waitFor();
  await setGps(START, 0, null);

  // ~60 Hz devicemotion: gravity along u = (0, cos tilt, sin tilt); vertical noise Gaussian (sigma __sigma) along u;
  // a hump adds a damped 1.8 Hz oscillation along u (as pulse.spec.mjs).
  await page.evaluate(({ tiltDeg, sigma }) => {
    const w = window;
    const th = (tiltDeg * Math.PI) / 180;
    const u = { x: 0, y: Math.cos(th), z: Math.sin(th) };
    w.__jolt = 0; w.__pulse = null; w.__pulses = []; w.__sigma = sigma;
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
    const gauss = () => { let s = 0; for (let i = 0; i < 12; i++) s += Math.random(); return s - 6; };
    w.__pump = setInterval(() => {
      const n = () => (Math.random() - 0.5) * 0.1;
      let b = w.__sigma * gauss();
      if (w.__pulse != null) {
        const t = (performance.now() - w.__pulse) / 1000;
        if (t > 1.2) w.__pulse = null;
        else b += 6 * Math.exp(-t / 0.35) * Math.sin(2 * Math.PI * 1.8 * t);
      }
      const j = w.__jolt > 0 ? (w.__jolt--, 9 * (w.__jolt % 2 ? 1 : -1)) : 0;
      const g = 9.81 + b;
      window.dispatchEvent(mk(
        { x: n(), y: g * u.y + n(), z: g * u.z + n() + j },
        { x: n(), y: b * u.y + n(), z: b * u.z + n() + j },
        { alpha: n(), beta: n(), gamma: n() }));
    }, 1000 / 60);
  }, { tiltDeg: TILT_DEG, sigma: FLAT_SIGMA });

  await page.locator('.toggle input').check(); // start is on the test route: keep GPS (no privacy trim)

  // ---------- 1. calibrate before Start ----------
  await page.getByTestId('cal-arm').click();
  await page.getByTestId('cal-start').waitFor();
  check((await page.evaluate(() => window.__permCalls)) >= 1, 'cal-arm asked for motion permission inside the tap (iOS stub called)');
  await page.getByRole('radio', { name: '10s' }).click();
  await setGps(START, CAL_KMH / 3.6, HEADING_DEG); // moving before the window opens
  await sleep(1200);
  await page.getByTestId('cal-start').click();
  await page.getByTestId('cal-running').waitFor();
  const tCal = Date.now();
  await driveFor(11, CAL_KMH);
  await page.getByTestId('cal-result').waitFor({ timeout: 5000 });
  console.log(`  calibration ran ${((Date.now() - tCal) / 1000).toFixed(1)} s`);
  const resText = (await page.getByTestId('cal-result').innerText()).replace(/\s+/g, ' ').trim();
  const quality = await page.getByTestId('cal-result').locator('.calq').first().textContent();
  const warns = await page.getByTestId('cal-result').locator('.warnbox').allInnerTexts();
  const sigma = Number(await page.getByTestId('cal-result').locator('.sumgrid > div').nth(0).locator('b').textContent());
  const trig = Number(await page.getByTestId('cal-result').locator('.sumgrid > div').nth(1).locator('b').textContent());
  calInfo = { quality: quality?.trim(), sigma, trig, warns };
  console.log(`  cal-result: ${resText}`);
  console.log(`  quality ${calInfo.quality}, sigma ${sigma}, trigger ${trig}, warnings: ${warns.length ? warns.join(' | ') : 'none'}`);
  check(['good', 'fair'].includes(calInfo.quality), `calibration quality good or fair (${calInfo.quality})`);
  check(sigma > 0.08 && sigma < 0.25, `calibrated sigma ${sigma} near the injected ${FLAT_SIGMA}`);
  check(Math.abs(trig - 1.2) < 0.01, `trigger ${trig} = T_min 1.2 (4 x sigma ${(4 * sigma).toFixed(2)} is below it)`);
  await page.screenshot({ path: `${SHOTS}/shot-cal-result.png`, fullPage: true });
  await page.getByTestId('cal-keep').click();
  await page.getByTestId('cal-summary').waitFor();
  console.log(`  cal-summary (setup): ${(await page.getByTestId('cal-summary').innerText()).replace(/\s+/g, ' ')}`);

  // ---------- 2. record: flat, 3 humps, flat ----------
  await parkGps(); // Start is locked above 10 km/h
  await sleep(1200);
  await page.getByTestId('start').click();
  await page.getByTestId('dashcam-no').click();
  await page.getByTestId('timer').waitFor();
  driveId = (await page.locator('.record .mono').last().textContent()).trim();
  console.log(`  drive ${driveId}`);
  check(await page.getByTestId('cal-summary').isVisible(), 'recording screen shows the kept calibration (cal-summary)');
  check(await page.getByTestId('live-empty').isVisible(), 'live feed starts empty');
  await sleep(1000);
  const bumpAt = Array.from({ length: HUMPS }, (_, k) => LEAD_S + HUMP_GAP_S * k);
  const total = bumpAt[bumpAt.length - 1] + TAIL_S;
  console.log(`  driving ${total} s at ${DRIVE_KMH} km/h, humps at ${bumpAt.join(', ')} s`);
  const tMove = Date.now();
  await driveFor(total, DRIVE_KMH, bumpAt);
  await sleep(500);
  const nLast = await page.getByTestId('live-last').count();
  const nRows = await page.getByTestId('live-event').count();
  const rows = (await page.getByTestId('live-event').allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim());
  const lastTxt = nLast ? (await page.getByTestId('live-last').innerText()).replace(/\s+/g, ' ').trim() : '';
  const feedTxt = (await page.getByTestId('live-feed').innerText()).replace(/\s+/g, ' ').trim();
  liveInfo = { nLast, nRows, rows, lastTxt };
  console.log(`  live-last: ${lastTxt}`);
  for (const r of rows) console.log(`  live-event: ${r}`);
  console.log(`  feed footer: ${feedTxt.slice(feedTxt.indexOf('event'))}`);
  check(nLast === 1 && nRows === HUMPS - 1, `live feed shows ${HUMPS} entries: ${nLast} live-last + ${nRows} live-event rows`);
  await page.screenshot({ path: `${SHOTS}/shot-live.png`, fullPage: true });

  // ---------- 3. stop, export ----------
  await parkGps();
  await sleep(1000);
  const stop = page.getByTestId('stop');
  await stop.scrollIntoViewIfNeeded(); // the live feed pushes Stop below a phone viewport
  const box = await stop.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down(); await sleep(2300); await page.mouse.up();
  const which = await Promise.race([
    page.getByTestId('sync-done').waitFor({ timeout: 15_000 }).then(() => 'sync', () => new Promise(() => {})),
    page.getByTestId('summary').waitFor({ timeout: 15_000 }).then(() => 'summary', () => new Promise(() => {})),
    sleep(15_000).then(() => { throw new Error('Stop long-press: neither the stop prompt nor the summary appeared'); }),
  ]);
  if (which === 'sync') {
    const jolt = (n = 6) => page.evaluate((k) => { window.__jolt = k; }, n);
    await sleep(300); await jolt(); await sleep(400); await jolt(); await sleep(400);
    await page.getByTestId('sync-done').click();
  }
  await page.getByTestId('summary').waitFor({ timeout: 120_000 });
  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 120_000 }),
    page.getByTestId('export').click(),
  ]);
  const RAW = await saveMarked(download, OUT);
  const injected = await page.evaluate(() => window.__pulses);
  check(injected.length === HUMPS, `${injected.length} humps injected`);

  const files = unzipSync(new Uint8Array(readFileSync(RAW)));
  const drive = JSON.parse(strFromU8(files['drive.json']));
  check(drive.drive_id === driveId, `exported drive is the recorded one (${drive.drive_id})`);
  const cals = drive.markers.filter((m) => m.type === 'calibration');
  check(cals.length >= 1, `drive.json has a 'calibration' marker (${cals.length})`);
  if (cals[0]) {
    const c = cals[0];
    console.log(`  calibration marker: quality ${c.quality}, sigma ${c.sigma_mps2}, threshold ${c.threshold_mps2}, mode ${c.mode}, v ${c.speed_kmh_median} km/h`);
    check(c.quality === calInfo.quality && Math.abs(c.sigma_mps2 - sigma) < 0.001 && c.mode === 'vertical', 'marker matches what the screen showed');
  }
  const liveLog = drive.client_log.filter((l) => l.type === 'live_event');
  console.log(`  client_log: ${drive.client_log.map((l) => l.type).join(', ')}`);
  for (const l of liveLog) console.log(`  live_event log: kind=${l.kind} grade=${l.grade} peak=${Number(l.jolt_peak).toFixed(2)} v=${l.speed_kmh} tags=${JSON.stringify(l.tags)}`);
  check(liveLog.length >= 1, `client_log has live_event entries (${liveLog.length})`);
  check(liveLog.length === HUMPS, `client_log live_event count ${liveLog.length} = ${HUMPS} (matches the screen)`);
  liveInfo.kinds = liveLog.map((l) => `${l.kind}/g${l.grade}`);

  // ---------- 4. import + process via make, throwaway store ----------
  console.log(make(['import-drive', `ZIP=${OUT}`]).trim().replace(/^/gm, '  import: '));
  let procOut = '';
  try { procOut = make(['process', `DRIVE=${driveId}`]); } catch (e) { procOut = `${e.stdout}\n${e.stderr}`; }
  console.log(procOut.trim().replace(/^/gm, '  process: '));
  check(/: SUCCEEDED/.test(procOut), 'pipeline SUCCEEDED');
  const detPath = `${DATA_DIR}/raw-store/derived/${driveId}/detections.json`;
  check(existsSync(detPath), `detections.json written in the throwaway store (${detPath})`);
  const dets = existsSync(detPath) ? JSON.parse(readFileSync(detPath, 'utf8')) : [];
  const breakers = dets.filter((d) => d.class === 'breaker');
  const hazards = dets.filter((d) => d.class === 'breaker' || d.class === 'bump_unknown');
  offlineInfo = { all: dets.length, breakers: breakers.length, hazards: hazards.length };
  for (const d of dets) {
    console.log(`    offline ${d.class.padEnd(13)} t=${((d.t_ms - tMove) / 1000).toFixed(2)} s of driving gps_ok=${d.gps_ok} v=${d.speed_mps} jolt_peak=${d.features?.jolt_peak} flags=${d.flags.join('|')}`);
  }
  console.log(`  offline detections: ${dets.length} total, ${breakers.length} breaker, ${hazards.length} breaker+bump_unknown; live: ${liveLog.length}`);
  check(breakers.length === HUMPS, `offline detector found ${HUMPS} breakers (${breakers.length}); live gave ${liveLog.length}`);
  check(consoleErrors.length === 0, `no console errors (${consoleErrors.length})`);
} catch (e) {
  fails.push(String(e?.stack ?? e));
  console.log('ERROR', e);
  try { await page.screenshot({ path: `${SHOTS}/sba-live-fail.png`, fullPage: true }); console.log(`screenshot ${SHOTS}/sba-live-fail.png`); } catch { /* */ }
} finally {
  await browser.close();
  rmSync(RAW_DIR, { recursive: true, force: true });
  if (KEEP) console.log(`  data dir kept: ${DATA_DIR}`); else rmSync(DATA_DIR, { recursive: true, force: true });
}

console.log(`\nSUMMARY cal ${JSON.stringify(calInfo)}\n  live ${JSON.stringify(liveInfo)}\n  offline ${JSON.stringify(offlineInfo)}`);
if (fails.length) {
  console.log(`\n${fails.length} FAILED`);
  process.exit(1);
}
console.log(`\nALL PASS. SIMULATED-marked zip saved to ${OUT}`);
