// End-to-end check of the uploader (STACK-LOCAL §3.1, §7): record a SYNTHETIC drive in headless Chromium, tap Upload,
// and wait until the local API has processed it. No phone, no AWS, no network beyond 127.0.0.1.
//
//   cd web && npx vite build && node e2e/upload.spec.mjs
//
// By default the script starts its own servers on non-default ports and a throwaway data dir:
//   API  : uv run --python 3.12 uvicorn sba.api.local_server:app --port 8771
//          SBA_DATA_DIR=<tmp> SBA_WRITE_PASSCODE=test SBA_WORKFLOW_SYNC=1
//   web  : npx vite preview --port 8772 (proxies /v1 to 8771; needs a prior `npx vite build`)
// Env:
//   SBA_E2E_URL      use an already running preview instead (then also set SBA_E2E_PASSCODE)
//   SBA_E2E_PASSCODE the API's SBA_WRITE_PASSCODE (default "test")
//   SBA_E2E_SECONDS  how long to record (default 70: the drive shape the pipeline is known to process)
//   SBA_E2E_KEEP     1 keeps the temp data dir
//   SBA_E2E_HEADED   1 to watch it
//
// The motion and GPS are SYNTHETIC. The app stamps every drive provenance "real" (it cannot know), so the drive only
// ever lands in the throwaway data dir, which is deleted at the end. A plumbing test, not a drive.
import { createRequire } from 'node:module';
import { execSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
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

const WEB_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const REPO = resolve(WEB_DIR, '..');
const PORT_API = Number(process.env.SBA_E2E_PORT_API || 8771);
const PORT_WEB = Number(process.env.SBA_E2E_PORT_WEB || 8772);
const OWN = !process.env.SBA_E2E_URL;
const URL_BASE = process.env.SBA_E2E_URL || `http://127.0.0.1:${PORT_WEB}`;
const PASS = process.env.SBA_E2E_PASSCODE || 'test';
const SECONDS = Number(process.env.SBA_E2E_SECONDS || 70);
const HEADED = process.env.SBA_E2E_HEADED === '1';

const START = { latitude: 12.9716, longitude: 77.5946 };
const M_PER_DEG_LAT = 111_195;
const fails = [];
const check = (ok, msg) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`); if (!ok) fails.push(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const procs = [];
const DATA = OWN ? mkdtempSync(`${tmpdir()}/sba-upload-e2e-`) : null;
function startProc(name, cmd, args, opts) {
  const p = spawn(cmd, args, { ...opts, stdio: ['ignore', 'pipe', 'pipe'], detached: true });
  const tail = [];
  const keep = (d) => { tail.push(...d.toString().split('\n')); while (tail.length > 40) tail.shift(); };
  p.stdout.on('data', keep); p.stderr.on('data', keep);
  p.tail = tail; p.label = name;
  procs.push(p);
  return p;
}
async function waitFor(url, ms, p) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    if (p && p.exitCode != null) throw new Error(`${p.label} exited:\n${p.tail.join('\n')}`);
    try { const r = await fetch(url); if (r.ok) return; } catch { /* not yet */ }
    await sleep(300);
  }
  throw new Error(`timed out waiting for ${url}${p ? `\n${p.tail.join('\n')}` : ''}`);
}
function stopAll() {
  for (const p of procs) { try { process.kill(-p.pid, 'SIGTERM'); } catch { /* gone */ } }
}

let browser;
try {
  if (OWN) {
    if (!existsSync(`${WEB_DIR}/dist/index.html`)) throw new Error('no web/dist: run `npx vite build` in web/ first');
    const env = {
      ...process.env, SBA_DATA_DIR: DATA, SBA_SQLITE_PATH: `${DATA}/sba.db`, SBA_WRITE_PASSCODE: PASS,
      SBA_WORKFLOW_SYNC: '1', SBA_STORAGE: 'local', SBA_STORE: 'sqlite', SBA_WORKFLOW: 'inproc', SBA_API_BASE: '/v1',
      SBA_PORT_API: String(PORT_API), SBA_PORT_WEB: String(PORT_WEB),
    };
    const api = startProc('api', 'uv', ['run', '--python', '3.12', 'uvicorn', 'sba.api.local_server:app', '--host', '127.0.0.1', '--port', String(PORT_API)], { cwd: REPO, env });
    const web = startProc('web', 'npx', ['vite', 'preview', '--port', String(PORT_WEB), '--host', '127.0.0.1', '--strictPort', '--bypass-lock'], { cwd: WEB_DIR, env });
    await waitFor(`http://127.0.0.1:${PORT_API}/v1/health`, 60_000, api);
    await waitFor(`${URL_BASE}/v1/health`, 30_000, web);
    console.log(`  servers up: API :${PORT_API}, preview :${PORT_WEB}, data ${DATA}`);
  }

  browser = await chromium.launch({ headless: !HEADED });
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true,
    geolocation: { ...START, accuracy: 5 }, permissions: ['geolocation'], acceptDownloads: true,
  });
  const page = await context.newPage();
  page.on('dialog', (d) => d.accept());
  page.on('pageerror', (e) => { console.log('PAGE ERROR', e.message); fails.push(`page error: ${e.message}`); });
  page.on('console', (m) => { if (m.type() === 'error') console.log('console.error', m.text()); });
  const sent = [];
  page.on('request', (r) => { if (/\/v1\//.test(r.url())) sent.push({ method: r.method(), url: r.url(), headers: r.headers() }); });

  // ---------- settings: passcode once, auto-upload OFF by default ----------
  await page.goto(`${URL_BASE}/drives`, { waitUntil: 'load' });
  await page.getByTestId('upload-settings').waitFor();
  check(!(await page.getByTestId('upload-auto').isChecked()), '"Upload automatically when online" is OFF by default');
  await page.getByTestId('upload-passcode').fill('wrong-on-purpose'); // fixed later from the summary card
  await page.getByTestId('upload-passcode-save').click();
  await page.getByText('Passcode saved on this phone.').waitFor();
  check(await page.evaluate(() => Object.values(localStorage).includes('wrong-on-purpose')), 'passcode kept in localStorage');

  // ---------- record a synthetic drive (same shape as record.spec.mjs) ----------
  await page.goto(`${URL_BASE}/record`, { waitUntil: 'load' });
  await page.getByTestId('start').waitFor();
  await page.evaluate(() => {
    const w = window;
    w.__jolt = 0;
    const mk = (ag, a, rr) => {
      try { return new DeviceMotionEvent('devicemotion', { accelerationIncludingGravity: ag, acceleration: a, rotationRate: rr, interval: 16 }); } catch {
        const e = new Event('devicemotion');
        Object.defineProperties(e, { accelerationIncludingGravity: { value: ag }, acceleration: { value: a }, rotationRate: { value: rr }, interval: { value: 16 } });
        return e;
      }
    };
    w.__pump = setInterval(() => {
      const n = () => (Math.random() - 0.5) * 0.2;
      const j = w.__jolt > 0 ? (w.__jolt--, 9 * (w.__jolt % 2 ? 1 : -1)) : 0;
      window.dispatchEvent(mk({ x: n(), y: 9.81 + n(), z: 0.3 + n() + j }, { x: n(), y: n(), z: n() + j }, { alpha: n(), beta: n(), gamma: n() }));
    }, 1000 / 60);
  });
  const jolt = (k = 6) => page.evaluate((x) => { window.__jolt = x; }, k);
  await page.locator('.toggle input').check(); // start is on the test route: no privacy trim
  await page.getByTestId('start').click();
  await page.getByTestId('dashcam-no').click();
  let i = 0;
  const t0 = Date.now();
  while (Date.now() - t0 < SECONDS * 1000) {
    i++;
    await context.setGeolocation({ latitude: START.latitude + (i * 10) / M_PER_DEG_LAT, longitude: START.longitude, accuracy: 5 });
    if (i % 20 === 10) await jolt(4);
    await sleep(1000);
  }
  const lastLat = START.latitude + (i * 10) / M_PER_DEG_LAT;
  await context.setGeolocation({ latitude: lastLat, longitude: START.longitude, accuracy: 5 });
  await sleep(1100);
  await context.setGeolocation({ latitude: lastLat + 1e-7, longitude: START.longitude, accuracy: 5 });
  await sleep(1100);
  const stop = page.getByTestId('stop');
  const box = await stop.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down(); await sleep(2300); await page.mouse.up();
  // "No dashcam" was answered, so Stop goes straight to the summary (no sync-tap prompt)
  await page.getByTestId('summary').waitFor({ timeout: 30_000 });
  const driveId = (await page.locator('[data-testid="summary"] .mono').first().textContent()).trim();
  check(/^[0-9A-HJKMNP-TV-Z]{26}$/.test(driveId), `recorded drive ${driveId}`);

  // ---------- the summary: Export first, then Upload ----------
  const summary = page.getByTestId('summary');
  const order = await summary.evaluate((el) => {
    const e = el.querySelector('[data-testid="export"]'), u = el.querySelector('[data-testid="upload"]');
    return e && u ? !!(e.compareDocumentPosition(u) & Node.DOCUMENT_POSITION_FOLLOWING) : null;
  });
  check(order === true, 'Export drive comes before Upload on the summary');
  check((await page.getByTestId('upload-state').textContent()).includes('on phone'), 'state before upload: on phone');

  // ---------- upload, with the network failing for every chunk after the first ----------
  // chunk-00000 goes up; every PUT of chunk-00001 is aborted (a dead network for that request), so the uploader backs
  // off and retries. Then the page is reloaded mid-upload: on load, the uploader resumes from IndexedDB and must send
  // only what is missing.
  // ---------- a wrong passcode: failed with a reason, Retry enabled, fix it inline ----------
  await page.getByTestId('upload').click();
  await page.getByTestId('upload-state').filter({ hasText: 'failed: passcode rejected' }).waitFor({ timeout: 15_000 });
  check(true, 'wrong passcode shows "failed: passcode rejected"');
  const retryBtn = page.getByTestId('upload');
  await page.waitForFunction(() => !document.querySelector('[data-testid="upload"]')?.disabled, null, { timeout: 5000 }).catch(() => {});
  check((await retryBtn.textContent()) === 'Retry upload' && await retryBtn.isEnabled(), 'button turns into an enabled "Retry upload"');
  await summary.getByTestId('upload-passcode').fill(PASS);
  await summary.getByTestId('upload-passcode-save').click();
  const firstGood = sent.length;

  let aborted = 0;
  await page.route('**/v1/_blob/**/chunk-00001.json.gz', (r) => { aborted++; return r.abort('internetdisconnected'); });
  const states = new Set();
  const t1 = Date.now();
  await page.getByTestId('upload').click(); // Retry upload
  let mid = '';
  while (Date.now() - t1 < 60_000) {
    mid = (await page.getByTestId('upload-state').textContent()).replace(/^Upload:\s*/, '').trim();
    states.add(mid);
    if (aborted >= 2 && /^uploading \d+%$/.test(mid)) break;
    await sleep(200);
  }
  const note = await page.locator('[data-testid="summary"] .upload p.dim').first().textContent().catch(() => '');
  console.log(`  mid-upload: "${mid}", ${aborted} aborted PUT(s), note "${note}"`);
  check(aborted >= 2, `the uploader retried the failing chunk (${aborted} tries)`);
  check(/^uploading [1-9]\d?%$/.test(mid), `state shows partial progress while failing ("${mid}")`);
  check(/retry in \d+ s/.test(note ?? ''), `retry note shown ("${note}")`);
  await page.unroute('**/v1/_blob/**/chunk-00001.json.gz');

  // ---------- reload: resume on page load ----------
  const blobsBefore = sent.filter((r) => r.method === 'PUT' && r.url.includes('chunk-00000')).length;
  await page.goto(`${URL_BASE}/drives`);
  const row = page.getByTestId('drive-row').filter({ hasText: driveId });
  await row.waitFor();
  let final = '';
  const t2 = Date.now();
  while (Date.now() - t2 < 120_000) {
    final = ((await row.getByTestId('drive-state').textContent()) ?? '').trim();
    states.add(final);
    if (final === 'processed' || final.startsWith('failed')) break;
    await sleep(200);
  }
  console.log(`  states seen: ${[...states].map((x) => x.replace(/\d+%/, 'N%')).filter((x, k, a) => a.indexOf(x) === k).join(' → ')}`);
  check(final === 'processed', `after a reload the upload resumes and the drive reaches processed (got "${final}")`);
  const blobsAfter = sent.filter((r) => r.method === 'PUT' && r.url.includes('chunk-00000')).length;
  check(blobsAfter === blobsBefore, 'chunk 0 was not sent again after the reload');
  const sumText = await row.getByTestId('upload-summary').textContent().catch(() => '');
  console.log(`  summary line: ${sumText}`);
  check(/^\d+ detections · \d+ new hazards/.test(sumText ?? ''), 'row shows detections and new hazards');
  check(await row.getByTestId('export').isVisible(), 'Export drive still offered after upload');
  check(await row.getByTestId('upload').count() === 0, 'no Upload button once processed');

  // ---------- the server agrees ----------
  const srv = await (await fetch(`${URL_BASE}/v1/drives/${driveId}`, { headers: { 'ngrok-skip-browser-warning': '1' } })).json();
  console.log(`  GET /v1/drives/${driveId}: ${JSON.stringify(srv)}`);
  check(srv.status === 'done' && srv.run_id === `${driveId}-a1`, `server status done, run ${srv.run_id}`);
  check(Number.isInteger(srv.summary?.detections) && srv.summary.detections >= 0, `server summary detections ${srv.summary?.detections}`);

  // ---------- what went over the wire ----------
  check(sent.slice(0, firstGood).filter((r) => r.method !== 'GET').length === 1, 'the wrong passcode cost one request, no retry loop');
  const writes = sent.slice(firstGood).filter((r) => r.method !== 'GET');
  const chunkKeys = new Set(writes.filter((r) => r.method === 'PUT' && r.url.includes('/v1/_blob/')).map((r) => r.url));
  check(chunkKeys.size >= 2, `${chunkKeys.size} distinct chunks PUT`);
  check(writes.every((r) => r.headers['x-sba-passcode'] === PASS), 'every write carries x-sba-passcode (same-origin API)');
  check(sent.every((r) => r.headers['ngrok-skip-browser-warning'] === '1'), 'every /v1 request carries ngrok-skip-browser-warning');
  const completes = writes.filter((r) => r.url.endsWith('/complete'));
  check(completes.length === 1, `one complete call (${completes.length})`);

} catch (e) {
  fails.push(String(e?.stack ?? e));
  console.log('ERROR', e);
} finally {
  try { await browser?.close(); } catch { /* */ }
  stopAll();
  if (DATA && process.env.SBA_E2E_KEEP !== '1') rmSync(DATA, { recursive: true, force: true });
}

if (fails.length) {
  for (const p of procs) if (fails.length) console.log(`--- ${p.label} log tail ---\n${p.tail.slice(-15).join('\n')}`);
  console.log(`\n${fails.length} FAILED`);
  process.exit(1);
}
console.log('\nALL PASS (SYNTHETIC drive, throwaway data dir)');
