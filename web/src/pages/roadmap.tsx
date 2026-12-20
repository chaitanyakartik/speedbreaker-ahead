// /roadmap (both logins): every mapped speed breaker of the published pack on a full-screen themed map, north-up and
// fitted to all of them. Only pack hazards with t === 'breaker'. State is recomputed from s / tl / H / ec at the phone's
// clock (CONTRACTS §5; the pack's `st` is display-only): confirmed = solid, unconfirmed / fading = "possible", lighter.
// Candidates are left out, as on /map and in the warner (they are below the chime threshold). Tap a breaker -> a small
// card (state, severity, last seen). No GPS: the map does not follow the phone.
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { Map as MlMap } from 'maplibre-gl';
import { LngLatBounds } from 'maplibre-gl';
import { useTheme } from '../theme/theme';
import { LiveMap, type MapMark } from '../components/LiveMap';
import { HazardIcon, Severity } from '../components/icons';
import { cachedPack, isSimulated, loadPack, packAgeMs, type Pack } from '../lib/pack';
import { lastSeenWords, roadBreakers, type RoadBreaker } from '../lib/roadmap';
import './roadmap.css';

function updatedWords(ms: number | null): string {
  if (ms == null) return '';
  const m = ms / 60000;
  if (m < 2) return 'Updated just now';
  if (m < 60) return `Updated ${Math.round(m)} min ago`;
  if (m < 48 * 60) return `Updated ${Math.round(m / 60)} h ago`;
  return `Updated ${Math.round(m / 1440)} days ago`;
}

const SEV_WORD: Record<number, string> = { 1: 'Mild', 2: 'Medium', 3: 'Severe' };

function Card({ b, now, onClose }: { b: RoadBreaker; now: number; onClose: () => void }) {
  const t = useTheme();
  const g = b.h.sev === 1 || b.h.sev === 2 || b.h.sev === 3 ? b.h.sev : null;
  return (
    <div class="rm-card" data-testid="roadmap-card" data-state={b.confirmed ? 'confirmed' : 'possible'}>
      <div class="rm-card__head">
        <span class={`rm-card__ic${b.confirmed ? '' : ' is-possible'}`}><HazardIcon kind="breaker" variant="filled" size={44} theme={t} /></span>
        <div class="rm-card__title">
          <b>Speed breaker</b>
          <span class="rm-tag" data-s={b.confirmed ? 'confirmed' : 'possible'}>{b.confirmed ? 'Confirmed' : b.state === 'fading' ? 'Fading' : 'Possible'}</span>
        </div>
        <button type="button" class="rm-x" aria-label="Close" onClick={onClose} data-testid="roadmap-card-close"><span aria-hidden="true" /></button>
      </div>
      <dl class="rm-facts">
        <div><dt>Severity</dt><dd>{g ? <><Severity grade={g} theme={t} />{SEV_WORD[g]}</> : 'Not graded yet'}</dd></div>
        <div><dt>Last seen</dt><dd>{lastSeenWords(b.h.tl, now)}</dd></div>
        {b.h.v != null && <div><dt>Slow to</dt><dd><b class="rm-num">{b.h.v}</b> km/h</dd></div>}
      </dl>
      {!b.confirmed && <p class="rm-card__note">Felt on a drive, not yet confirmed by enough passes.</p>}
    </div>
  );
}

export function RoadMapPage() {
  const t = useTheme();
  const [pack, setPack] = useState<Pack | null>(() => cachedPack());
  const [loading, setLoading] = useState(true);
  const [sel, setSel] = useState<string | null>(null);
  const [map, setMap] = useState<MlMap | null>(null);
  const [now] = useState(() => Date.now());
  const fitted = useRef(false);

  useEffect(() => {
    let live = true;
    loadPack().then((lp) => { if (live) { if (lp) setPack(lp.pack); setLoading(false); } }, () => { if (live) setLoading(false); });
    return () => { live = false; };
  }, []);

  const breakers = useMemo(() => roadBreakers(pack, now), [pack, now]);
  const nConf = breakers.filter((b) => b.confirmed).length;
  // one size, no severity pips on the map (the card shows severity); possible first so confirmed draw on top
  const marks = useMemo<MapMark[]>(() => [...breakers].reverse().map((b) => ({
    id: b.h.id, lat: b.h.lat, lon: b.h.lon, kind: 'breaker' as const, source: 'live' as const, t: 0, possible: !b.confirmed,
  })), [breakers]);
  const selected = breakers.find((b) => b.h.id === sel) ?? null;

  // fit to every breaker once both the map and the pack are there (north-up, no tilt)
  useEffect(() => {
    if (!map || !marks.length || fitted.current) return;
    fitted.current = true;
    const bb = new LngLatBounds();
    for (const m of marks) bb.extend([m.lon, m.lat]);
    const bottom = t === 'sign' ? 200 : 190;
    try {
      map.fitBounds(bb, { padding: { top: 130, bottom, left: 44, right: 44 }, maxZoom: 16, duration: 0, bearing: 0, pitch: 0 });
    } catch { /* tiny viewport: keep the default view */ }
  }, [map, marks.length]);

  const sim = isSimulated(pack);
  return (
    <div class="scr rm" data-theme={t} data-testid="roadmap">
      <LiveMap marks={marks} fix={null} follow={false} headingUp={false} pitch={0} zoom={12} showRecenter={false}
        onReady={setMap} onMarkClick={(id) => setSel((cur) => (cur === id ? null : id))} selectedId={sel} />
      <header class="rm-top">
        <a class="rm-back" href="/" aria-label="Back to home" data-testid="roadmap-back"><span aria-hidden="true" /></a>
        <div class="rm-title">
          <h1>Road map</h1>
          <p data-testid="roadmap-count">
            {loading && !pack ? 'Loading the map…'
              : breakers.length === 0 ? 'No speed breakers mapped yet'
              : <><b>{breakers.length}</b> speed breaker{breakers.length === 1 ? '' : 's'} mapped</>}
          </p>
        </div>
        {sim && <span class="rm-sim">Simulated</span>}
      </header>
      <div class="rm-bottom">
        {selected ? <Card b={selected} now={now} onClose={() => setSel(null)} /> : (
          <div class="rm-legend" data-testid="roadmap-legend">
            <div class="rm-legend__row">
              <span class="rm-key"><HazardIcon kind="breaker" variant="filled" size={30} theme={t} /><span><b>{nConf}</b>Confirmed</span></span>
              <span class="rm-key is-possible"><span class="rm-key__ic"><HazardIcon kind="breaker" variant="filled" size={30} theme={t} /></span><span><b>{breakers.length - nConf}</b>Possible</span></span>
            </div>
            <p class="rm-legend__note">Tap a breaker for details{pack ? ` · ${updatedWords(packAgeMs(pack, now))}` : ''}</p>
          </div>
        )}
      </div>
    </div>
  );
}
