// Corner pill on every page except /drive (STACK-LOCAL §3.1): "{hz} Hz · GPS ±m · online/offline"; tap -> /debug.
// Inert while controls are locked (SPEC §3.1), so a stray tap while moving does nothing.
import { controlsLocked, useStatus } from './status';
import { navigate } from '../app';

export function DebugPill() {
  const s = useStatus();
  const locked = controlsLocked(s);
  const hz = s.imuHz != null ? `${Math.round(s.imuHz)} Hz` : '— Hz';
  const gps = s.gpsAccM != null ? `GPS ±${Math.round(s.gpsAccM)} m` : 'GPS —';
  const net = s.online ? 'online' : 'offline';
  const cls = s.imuHz == null ? '' : s.imuHz < 25 ? 'bad' : s.imuHz < 45 ? 'warn' : 'ok';
  return (
    <button
      type="button"
      class={`debugpill ${cls}`}
      aria-label="Open debug"
      disabled={locked}
      onClick={() => { if (!controlsLocked()) navigate('/debug'); }}
    >
      {s.recording && <span class="recdot small" aria-hidden="true" />}
      {hz} · {gps} · {net}
    </button>
  );
}
