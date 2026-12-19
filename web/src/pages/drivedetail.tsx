// /drives/:id: one past drive from the server (GET /v1/drives/{id}, docs/CONTRACTS.md §14) on the themed map, north-up
// and fitted to the track: the track line, the passenger's taps (hollow), live detector events and offline detections
// (filled), each source switchable in the legend; the summary; Export if the drive is still on this phone.
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { Map as MlMap } from 'maplibre-gl';
import { driveIdFromPath } from '../app';
import { useTheme } from '../theme/theme';
import { LiveMap, type MapMark } from '../components/LiveMap';
import { HazardIcon } from '../components/icons';
import { StageTag } from '../components/StageTag';
import { AuthRequiredError, getDrive, type DriveDetail } from '../lib/drivesapi';
import { boundsOf, detailMarks, trackLonLat } from '../lib/marks';
import { getDrive as getLocalDrive } from '../lib/idb';
import { shortDeviceId } from '../lib/device';
import { ExportPanel } from './drives';
import { PageHead, statusWord } from './ui';

type Src = MapMark['source'];
const KIND_WORD = { breaker: 'Speed breaker', pothole: 'Pothole', bump: 'Bump', rough: 'Rough road' } as const;

export function DriveDetailPage() {
  const t = useTheme();
  const id = driveIdFromPath(location.pathname) ?? '';
  const [d, setD] = useState<DriveDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [local, setLocal] = useState(false);
  const [show, setShow] = useState<Record<Src, boolean>>({ label: true, live: true, detection: true });
  const [all, setAll] = useState(false); // false: only events worth showing (pop-ups / breaker rule) + your taps
  const [ready, setReady] = useState(false);
  const map = useRef<MlMap | null>(null);

  useEffect(() => {
    let live = true;
    getDrive(id).then((r) => { if (live) setD(r); }, (e) => {
      if (!live || e instanceof AuthRequiredError) return;
      const m = (e as Error)?.message || String(e);
      setErr(e instanceof TypeError || /failed to fetch|networkerror|abort/i.test(m)
        ? 'Offline or the server is unreachable. Try again when you have signal.' : `Could not load this drive (${m}).`);
    });
    getLocalDrive(id).then((r) => { if (live) setLocal(!!r); }, () => {});
    return () => { live = false; };
  }, [id]);

  const track = useMemo(() => (d ? trackLonLat(d.track) : []), [d]);
  const marks = useMemo(() => (d ? detailMarks(d) : []), [d]);
  const kept = (m: MapMark) => all || m.source === 'label' || m.confident === true;
  const shown = useMemo(() => marks.filter((m) => show[m.source] && kept(m)), [marks, show, all]);
  const n = (s: Src) => marks.filter((m) => m.source === s && kept(m)).length;
  const nAll = (s: Src) => marks.filter((m) => m.source === s).length;
  const hidden = marks.filter((m) => m.source !== 'label' && !kept(m)).length;
  const kindsShown = (['breaker', 'pothole', 'bump', 'rough'] as const).filter((k) => shown.some((m) => m.kind === k));

  // fit the camera to everything once both the map and the data are there
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !d) return;
    const b = boundsOf([...track, ...marks.map((x) => [x.lon, x.lat] as [number, number])]);
    if (b) m.fitBounds(b, { padding: 48, maxZoom: 17, duration: 0 });
  }, [ready, d]);

  const s = d?.drive;
  const det = s?.n_detections;
  const nDet = det ? det.breaker + det.bump_unknown + det.bump + det.rough_stretch + det.rumble : null;
  const start: [number, number] | undefined = track[0];
  return (
    <main class="app" data-testid="drive-detail">
      <PageHead back="/" title={s ? new Date(s.started_at ?? 0).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'Drive'}
        sub={s && <><StageTag stage={s.stage} /><span class="app-pill" data-s={s.status}>{statusWord(s.status)}</span>
          <span>{s.device_name || `Phone ${shortDeviceId(s.device_id)}`}</span></>} />
      {err && (
        <div class="app-errbox" role="alert">
          <p class="app-err">{err}</p>
          <button type="button" class="app-btn app-btn--wide" onClick={() => location.reload()}>Retry</button>
        </div>
      )}
      {!d && !err && <p class="app-note">Loading…</p>}
      {d && (
        <>
          <div class="dd-map" data-testid="dd-map" data-track-points={track.length} data-marks-label={n('label')} data-marks-live={n('live')}
            data-marks-detection={n('detection')} data-map-ready={ready ? '1' : '0'}>
            {track.length || marks.length ? (
              <LiveMap fix={null} follow={false} headingUp={false} pitch={0} zoom={15} center={start} track={track} marks={shown}
                showRecenter={false} freshMs={0} trackArrows onReady={(m) => { map.current = m; setReady(true); }} />
            ) : <div class="app-empty" style="margin:16px">No GPS positions in this drive.</div>}
          </div>
          <div class="dd-legend" role="group" aria-label="Show on map">
            <span class="app-chip is-on" aria-hidden="true"><span class="dd-trackkey" />Track</span>
            {([['label', 'Your taps', 'hollow'], ['live', 'Live detector', 'filled'], ['detection', 'Offline detector', 'filled']] as const).map(([src, txt, v]) => (
              <button type="button" class={`app-chip dd-src${show[src] ? ' is-on' : ''}`} aria-pressed={show[src]} onClick={() => setShow({ ...show, [src]: !show[src] })} data-testid={`dd-src-${src}`}>
                {/* the same icon + treatment the map uses for this source */}
                <span class={`dd-key sba-mark--${src}`}><HazardIcon kind="breaker" variant={v} size={src === 'detection' ? 14 : t === 'sign' ? 22 : 18} theme={t} /></span>{txt}<small>{all || src === 'label' ? n(src) : `${n(src)} of ${nAll(src)}`}</small>
              </button>
            ))}
            <button type="button" class={`app-chip dd-all${all ? ' is-on' : ''}`} aria-pressed={all} onClick={() => setAll(!all)} data-testid="dd-all">
              {all ? 'All events' : `All events (+${hidden})`}
            </button>
          </div>
          <p class="app-note dd-explain" data-testid="dd-explain">
            {all ? 'Every event the detectors logged, most of them small jolts that were never spoken or shown while driving.'
              : 'Shown: your taps, the live pop-ups, and offline events that pass the breaker rule. The arrows show the direction of travel.'}
          </p>
          {kindsShown.length > 0 && (
            <div class="dd-kinds" data-testid="dd-kinds" aria-label="What the icons mean">
              {kindsShown.map((k) => (
                <span class="dd-kind"><HazardIcon kind={k} variant="filled" size={t === 'sign' ? 20 : 16} theme={t} />{KIND_WORD[k]}</span>
              ))}
              <span class="dd-kind"><HazardIcon kind="breaker" variant="hollow" size={t === 'sign' ? 20 : 16} theme={t} />outline = your tap</span>
            </div>
          )}
          <div class="dd-grid">
            <div><b>{s!.minutes != null ? s!.minutes.toFixed(1) : '—'}</b><span>minutes</span></div>
            <div><b>{s!.km != null ? s!.km.toFixed(2) : '—'}</b><span>km</span></div>
            <div><b>{s!.n_live_events}</b><span>live events</span></div>
            <div><b>{s!.n_labels.breaker}</b><span>breakers tapped</span></div>
            <div><b>{s!.n_labels.pothole}</b><span>potholes tapped</span></div>
            <div><b>{nDet ?? '—'}</b><span>detections</span></div>
          </div>
          {det && (
            <p class="app-note">Offline detector: {det.breaker} breaker, {det.bump_unknown + det.bump} bump, {det.rough_stretch} rough stretch, {det.rumble} rumble.
              {' '}Road stretches tapped: {s!.n_labels.road_good} good, {s!.n_labels.road_bad} bad.</p>
          )}
          <dl class="dd-kv app-card">
            <dt>Vehicle</dt><dd>{typeof s!.vehicle === 'string' ? s!.vehicle : (s!.vehicle as { class?: string } | null)?.class ?? '—'}{s!.mount ? ` · ${s!.mount}` : ''}</dd>
            <dt>Phone</dt><dd>{s!.device_name ?? 'Unnamed phone'} <span class="app-note">({shortDeviceId(s!.device_id)})</span></dd>
            <dt>Drive id</dt><dd class="mono" style="font-size:13px">{s!.drive_id}</dd>
            {s!.simulated && <><dt>Data</dt><dd><span class="label-sim">SIMULATED</span></dd></>}
          </dl>
        </>
      )}
      {local && <div class="app-card"><h3 class="app-h3">Still on this phone</h3><ExportPanel driveId={id} /></div>}
    </main>
  );
}
