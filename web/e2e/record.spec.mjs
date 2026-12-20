// End-to-end check of the phone recorder (logs in first: every page is behind the login gate; needs the API too) in headless Chromium (no phone, synthetic sensors).
//
//   cd web && npx vite build && SBA_PORT_WEB=8732 npx vite preview &      # or any port; then:
//   SBA_E2E_URL=http://127.0.0.1:8732 node e2e/record.spec.mjs
//
// Env:
//   SBA_E2E_URL      the running `vite preview` (default http://127.0.0.1:8732)
//   SBA_E2E_SECONDS  how long to record (default 70, so at least 2 chunks exist)
//   SBA_E2E_OUT      where to save the exported zip (default /tmp/sba-e2e.sba.zip)
//   SBA_E2E_ON_ROUTE 1 (default) ticks "start is on the test route" so GPS is kept; 0 tests the 300 m privacy trim
//   SBA_E2E_HEADED   1 to watch it
//
// The motion and GPS here are SYNTHETIC (a ~60 Hz devicemotion pump and a fake position moving ~10 m/s north).
// The app exports every drive as provenance "real" (it cannot know); the script asserts on that untouched download,
// then saves the copy at SBA_E2E_OUT re-marked per CONTRACTS §1 as "simulated": true, "provenance": "SIMULATED",
// "source": "synthetic", so it can never enter the real store as a real drive. It is a plumbing test, not a drive.
import { createRequire } from 'node:module';
import { execSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname } from 'node:path';
import { launch, loadPlaywright, loginAndGo } from './lib.mjs';

const require = createRequire(import.meta.url);
const { chromium } = loadPlaywright(); // lib.mjs: also SBA_PLAYWRIGHT_DIR
const { unzipSync, zipSync, gunzipSync, strFromU8, strToU8 } = require('fflate');

const URL_BASE = process.env.SBA_E2E_URL || 'http://127.0.0.1:8732';
const SECONDS = Number(process.env.SBA_E2E_SECONDS || 70);
const OUT = process.env.SBA_E2E_OUT || '/tmp/sba-e2e.sba.zip';
const ON_ROUTE = (process.env.SBA_E2E_ON_ROUTE ?? '1') !== '0';
const HEADED = process.env.SBA_E2E_HEADED === '1';

const START = { latitude: 12.9716, longitude: 77.5946 };
const M_PER_DEG_LAT = 111_195;
const fails = [];
const check = (ok, msg) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`); if (!ok) fails.push(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const RAW_DIR = mkdtempSync(`${tmpdir()}/sba-e2e-`);

/** Save the download untouched for the asserts, and a SIMULATED-marked copy at `out` for the integrator. */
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

const browser = await launch(chromium, !HEADED);
const context = await browser.newContext({
  viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true,
  geolocation: { ...START, accuracy: 5 }, permissions: ['geolocation'], acceptDownloads: true,
});
const page = await context.newPage();
page.on('dialog', (d) => d.accept()); // the "Leave site?" prompt while recording
page.on('pageerror', (e) => { console.log('PAGE ERROR', e.message); fails.push(`page error: ${e.message}`); });
page.on('console', (m) => { if (m.type() === 'error') console.log('console.error', m.text()); });

try {
  await loginAndGo(page, URL_BASE, '/record');
  await page.getByTestId('start').waitFor();

  // Synthetic devicemotion at ~60 Hz: gravity on y (phone upright), small noise, and an optional jolt.
  const installPump = () => page.evaluate(() => {
    const w = window;
    w.__jolt = 0;
    const mk = (ag, a, rr) => {
      try {
        return new DeviceMotionEvent('devicemotion', { accelerationIncludingGravity: ag, acceleration: a, rotationRate: rr, interval: 16 });
      } catch {
        const e = new Event('devicemotion');
        Object.defineProperties(e, {
          accelerationIncludingGravity: { value: ag }, acceleration: { value: a }, rotationRate: { value: rr }, interval: { value: 16 },
        });
        return e;
      }
    };
    w.__pump = setInterval(() => {
      const n = () => (Math.random() - 0.5) * 0.2;
      const j = w.__jolt > 0 ? (w.__jolt--, 9 * (w.__jolt % 2 ? 1 : -1)) : 0;
      window.dispatchEvent(mk({ x: n(), y: 9.81 + n(), z: 0.3 + n() + j }, { x: n(), y: n(), z: n() + j }, { alpha: n(), beta: n(), gamma: n() }));
    }, 1000 / 60);
  });
  await installPump();
  const jolt = (n = 6) => page.evaluate((k) => { window.__jolt = k; }, n);

  // the checkbox is "Hide GPS near start and end" (privacy trim, off by default since 2026-12-18)
  if (!ON_ROUTE) await page.locator('.toggle input').check();
  await page.getByTestId('start').click();
  await page.getByTestId('dashcam-yes').click();
  await page.getByTestId('peak').waitFor();
  await sleep(300); await jolt(); await sleep(400); await jolt();
  await sleep(500);
  const peakText = await page.getByTestId('peak').textContent();
  check(/peak \d+\.\d m\/s²/.test(peakText ?? ''), `sync-tap prompt shows a peak (${peakText?.trim()})`);
  await page.getByTestId('sync-done').click();

  // Pill -> /debug -> a plain <a href="/record"> link back: the recording must survive (no page reload).
  const idBefore = (await page.locator('.record .mono').last().textContent()).trim();
  // the survey screen has no pill (it owns the whole screen): go to /debug the way an in-app link does
  await page.evaluate(() => { history.pushState(null, '', '/debug'); dispatchEvent(new PopStateEvent('popstate')); });
  await page.getByTestId('back-to-record').waitFor();
  await page.locator('a[href="/record"]').first().click();
  await page.getByTestId('timer').waitFor();
  const idAfter = (await page.locator('.record .mono').last().textContent()).trim();
  const navOk = await page.evaluate(() => performance.getEntriesByType('navigation').length === 1 && location.pathname === '/record');
  check(idBefore === idAfter && navOk, `recording survives /debug -> link back (${idAfter})`);

  // Drive north ~10 m/s: one fix a second. Chromium's emulation gives no coords.speed, so the app computes it,
  // which also exercises the >10 km/h control lock (pad and Stop must keep working).
  let labelsExpected = 0;
  let lockSeen = false;
  const t0 = Date.now();
  let i = 0;
  while (Date.now() - t0 < SECONDS * 1000) {
    i++;
    await context.setGeolocation({ latitude: START.latitude + (i * 10) / M_PER_DEG_LAT, longitude: START.longitude, accuracy: 5 });
    if (i === 5) {
      lockSeen = await page.getByText('Moving: pad and Stop only').isVisible();
      check(lockSeen, 'speed lock engages above 10 km/h (computed speed)');
      check(await page.getByTestId('pad-breaker').isEnabled(), 'pad stays enabled under the lock');
    }
    if (i % 20 === 10) { await jolt(4); await page.getByTestId('pad-breaker').click(); labelsExpected++; }
    if (i % 20 === 12) { await page.getByTestId('pad-pothole').click(); labelsExpected++; }
    if (i === 13) { await page.getByTestId('pad-bad').click(); await page.getByTestId('pad-undo').click(); }
    if (i % 10 === 0) {
      const chunks = await page.getByTestId('chip-chunks').textContent();
      const samples = await page.getByTestId('chip-samples').textContent();
      console.log(`  t=${i}s  ${chunks}  ${samples}  ${await page.getByTestId('chip-hz').textContent()}`);
    }
    await sleep(1000);
  }
  // Park: two near-identical fixes so the computed speed drops to 0 before Stop.
  const lastLat = START.latitude + (i * 10) / M_PER_DEG_LAT;
  await context.setGeolocation({ latitude: lastLat, longitude: START.longitude, accuracy: 5 });
  await sleep(1100);
  await context.setGeolocation({ latitude: lastLat + 1e-7, longitude: START.longitude, accuracy: 5 });
  await sleep(1100);

  // Stop = 2 s long-press. A short press must NOT stop.
  const stop = page.getByTestId('stop');
  const box = await stop.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down(); await sleep(500); await page.mouse.up();
  await sleep(300);
  check(await stop.isVisible() && !(await page.getByTestId('sync-done').isVisible().catch(() => false)), 'a 0.5 s press does not stop');
  await page.mouse.down(); await sleep(2300); await page.mouse.up();
  await page.getByTestId('sync-done').waitFor({ timeout: 5000 });
  await sleep(300); await jolt(); await sleep(400); await jolt(); await sleep(400);
  await page.getByTestId('sync-done').click();

  await page.getByTestId('summary').waitFor({ timeout: 30_000 });
  const sumHz = Number(await page.getByTestId('sum-hz').textContent());
  console.log(`  summary Hz ${sumHz}`);

  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 30_000 }),
    page.getByTestId('export').click(),
  ]);
  const RAW = await saveMarked(download, OUT);
  check(/^[0-9A-HJKMNP-TV-Z]{26}\.sba\.zip$/.test(download.suggestedFilename()), `download name ${download.suggestedFilename()}`);

  // ---------- the zip, per CONTRACTS §2 ----------
  const files = unzipSync(new Uint8Array(readFileSync(RAW)));
  const names = Object.keys(files).sort();
  console.log(`  zip: ${names.join(', ')}`);
  check(names.every((n) => n === 'drive.json' || /^chunk-\d{5}\.json\.gz$/.test(n)), 'zip root holds only drive.json and chunk-NNNNN.json.gz (no folders)');
  check(names.includes('drive.json'), 'drive.json present');
  const drive = JSON.parse(strFromU8(files['drive.json']));
  const chunkNames = names.filter((n) => n.startsWith('chunk-'));
  check(drive.schema === 'sba.drive/1', 'drive schema sba.drive/1');
  check(/^[0-9A-HJKMNP-TV-Z]{26}$/.test(drive.drive_id), `drive_id is a ULID (${drive.drive_id})`);
  check(download.suggestedFilename() === `${drive.drive_id}.sba.zip`, 'file name is <drive_id>.sba.zip');
  check(drive.source === 'pwa' && drive.provenance === 'real' && drive.status === 'on_phone' && drive.accel_sign === 1 && drive.app_version === '0.1.0',
    'source pwa, provenance real, status on_phone, accel_sign 1, app_version 0.1.0');
  check(/^d_[0-9a-f]+$/.test(drive.device_id), `device_id ${drive.device_id}`);
  check(chunkNames.length >= 2 || SECONDS < 61, `at least 2 chunks (${chunkNames.length})`);
  check(drive.n_chunks === chunkNames.length, `n_chunks ${drive.n_chunks} equals chunk files ${chunkNames.length}`);
  check(chunkNames.every((n, k) => n === `chunk-${String(k).padStart(5, '0')}.json.gz`), 'chunk seq continuous from 0');
  check(Array.isArray(drive.clock_pairs) && drive.clock_pairs.length >= Math.floor(SECONDS / 10), `clock pairs every 10 s (${drive.clock_pairs.length})`);
  const syncs = drive.markers.filter((m) => m.type === 'sync_tap');
  check(syncs.length === 2, `two sync_tap markers (${syncs.length})`);
  check(syncs.every((m) => typeof m.peak_abs_a_mps2 === 'number' && m.peak_abs_a_mps2 > 12), `sync peaks recorded (${syncs.map((m) => m.peak_abs_a_mps2).join(', ')})`);
  check(drive.passenger_labels.length === labelsExpected, `passenger labels ${drive.passenger_labels.length} = ${labelsExpected} (undo removed one)`);
  check(drive.privacy_trim_m === (ON_ROUTE ? 0 : 300) && drive.start_on_route === ON_ROUTE, `privacy_trim_m ${drive.privacy_trim_m}`);
  const hz = drive.imu_rate_hz_measured;
  check(typeof hz === 'number' && hz > 40 && hz < 80, `plausible measured rate ${hz} Hz (pump is ~60 Hz)`);
  check(Math.abs(sumHz - hz) < 0.15, 'summary Hz matches drive.json');

  let nImu = 0, nGps = 0, nNullLat = 0, lastT = -Infinity, monotonic = true;
  for (const [k, n] of chunkNames.entries()) {
    const ch = JSON.parse(strFromU8(gunzipSync(files[n])));
    const imuLens = Object.values(ch.imu).map((a) => a.length);
    const gpsLens = Object.values(ch.gps).map((a) => a.length);
    check(ch.schema === 'sba.chunk/1' && ch.drive_id === drive.drive_id && ch.seq === k, `${n}: header (seq ${ch.seq})`);
    check(Object.keys(ch.imu).sort().join() === 'ax,ay,az,gx,gy,gz,interval_ms,lax,lay,laz,t_mono_ms', `${n}: imu columns`);
    check(Object.keys(ch.gps).sort().join() === 'acc_m,heading_deg,lat,lon,speed_mps,t_epoch_ms,t_recv_mono_ms', `${n}: gps columns`);
    check(imuLens.every((x) => x === imuLens[0]) && gpsLens.every((x) => x === gpsLens[0]), `${n}: equal-length arrays (imu ${imuLens[0]}, gps ${gpsLens[0]})`);
    check(ch.t1_mono_ms >= ch.t0_mono_ms, `${n}: t0 <= t1`);
    for (const t of ch.imu.t_mono_ms) { if (!(t > lastT)) monotonic = false; lastT = t; }
    nImu += imuLens[0]; nGps += gpsLens[0];
    nNullLat += ch.gps.lat.filter((v) => v == null).length;
  }
  check(monotonic, 'imu t_mono_ms strictly increasing across chunks');
  check(nImu > SECONDS * 40, `samples ${nImu} for ${SECONDS} s`);
  check(nGps >= SECONDS * 0.8, `GPS fixes ${nGps}`);
  if (ON_ROUTE) check(nNullLat === 0, 'no GPS trimmed (start on route)');
  else check(nNullLat > 0 && nNullLat <= nGps, `privacy trim nulled ${nNullLat} of ${nGps} fixes`);

  // My drives lists it.
  await page.goto(`${URL_BASE}/drives`);
  await page.getByTestId('drive-row').first().waitFor();
  const rowText = await page.getByTestId('drive-row').first().textContent();
  // logged in, so recorder.stop() auto-uploads: the row may already say uploading/processing/processed
  check(rowText.includes(drive.drive_id) && /on phone|uploading|processing|processed|uploaded/.test(rowText), '/drives lists the drive (on phone or auto-uploaded)');

  // ---------- crash recovery: record ~12 s, reload mid-drive, finalise from /drives, export ----------
  if ((process.env.SBA_E2E_RECOVERY ?? '1') !== '0') {
    await page.goto(`${URL_BASE}/record`);
    await installPump();
    await page.getByTestId('start').click();
    await page.getByTestId('dashcam-no').click();
    for (let k = 0; k < 12; k++) {
      await context.setGeolocation({ latitude: lastLat + (k * 3) / M_PER_DEG_LAT, longitude: START.longitude, accuracy: 5 });
      await sleep(1000);
    }
    const lostId = (await page.locator('.record .mono').last().textContent()).trim();
    await page.reload(); // the tab "crashes": no Stop
    await page.goto(`${URL_BASE}/drives`);
    const row = page.getByTestId('drive-row').filter({ hasText: lostId });
    await row.waitFor();
    check((await row.textContent()).includes('interrupted'), `reloaded drive ${lostId} shows as interrupted`);
    await row.getByRole('button', { name: 'Finalise' }).click();
    await row.getByText('on phone').waitFor({ timeout: 15_000 });
    const [dl2] = await Promise.all([page.waitForEvent('download', { timeout: 30_000 }), row.getByTestId('export').click()]);
    const out2 = OUT.replace(/\.sba\.zip$/, '') + '-recovered.sba.zip';
    const raw2 = await saveMarked(dl2, out2);
    const f2 = unzipSync(new Uint8Array(readFileSync(raw2)));
    const d2 = JSON.parse(strFromU8(f2['drive.json']));
    const c2 = Object.keys(f2).filter((n) => n.startsWith('chunk-')).sort();
    let n2 = 0;
    for (const n of c2) n2 += JSON.parse(strFromU8(gunzipSync(f2[n]))).imu.t_mono_ms.length;
    check(d2.drive_id === lostId && d2.n_chunks === c2.length && c2.length >= 1, `recovered drive: ${c2.length} chunk(s), n_chunks ${d2.n_chunks}`);
    // A crash loses at most the last 5 s: ~12 s recorded, at least ~5 s must survive.
    check(n2 > 5 * 40, `recovered ${n2} samples from the 5 s blocks`);
    check(d2.client_log.some((l) => l.type === 'recovered_blocks'), 'client_log notes the recovery');
    check(d2.ended_at != null && d2.imu_rate_hz_measured > 40, `recovered drive has ended_at and rate ${d2.imu_rate_hz_measured}`);
  }
} catch (e) {
  fails.push(String(e?.stack ?? e));
  console.log('ERROR', e);
  try { await page.screenshot({ path: '/tmp/sba-e2e-fail.png', fullPage: true }); console.log('screenshot /tmp/sba-e2e-fail.png'); } catch { /* */ }
} finally {
  await browser.close();
  rmSync(RAW_DIR, { recursive: true, force: true });
}

if (fails.length) {
  console.log(`\n${fails.length} FAILED`);
  process.exit(1);
}
console.log(`\nALL PASS. SIMULATED-marked zip saved to ${OUT}`);
