import { useState } from 'preact/hooks';
import { useStatus } from '../lib/status';

const SAFETY_KEY = 'sba.safety.v1';
const isLaptop = typeof matchMedia !== 'undefined' && matchMedia('(pointer: fine)').matches && !('ontouchstart' in window);

function SafetyCard({ onOk }: { onOk: () => void }) {
  return (
    <div class="card" role="dialog" aria-label="Safety">
      <h3>Before you drive</h3>
      <p>Set this up before you drive. While moving, it only talks. A passenger handles recording and muting.</p>
      <p>Advice from past passes, not a safety limit. Obey road signs and conditions.</p>
      <p>Phone in a rigid dash or windscreen mount, screen on, charger in.</p>
      <button class="primary" onClick={onOk}>I understand</button>
    </div>
  );
}

export function Home() {
  const s = useStatus();
  const [ok, setOk] = useState(() => { try { return localStorage.getItem(SAFETY_KEY) === '1'; } catch { return false; } });
  const accept = () => { try { localStorage.setItem(SAFETY_KEY, '1'); } catch { /* private mode */ } setOk(true); };
  const tiles = [
    { href: '/drive', title: 'Drive with warnings', note: isLaptop ? 'Best on a phone' : 'Voice warnings before each mapped breaker' },
    { href: '/record', title: 'Record a drive', note: isLaptop ? 'Best on a phone' : 'Passenger records motion + GPS' },
    { href: '/map', title: 'Map', note: 'Breakers coloured by severity' },
    { href: '/demo', title: 'Desk demo (REPLAY)', note: 'The warning engine on a recorded drive' },
  ];
  if (isLaptop) tiles.unshift(tiles.splice(3, 1)[0]);
  return (
    <div class="page">
      <h1 style="margin-bottom:4px">Speed-Breaker Ahead</h1>
      <p style="margin-top:0;color:var(--dim)">Know every speed breaker before you see it.</p>
      {!ok && <SafetyCard onOk={accept} />}
      <div class="tiles">
        {tiles.map((t) => (
          <a class="tile" href={t.href}><h3>{t.title}</h3><div style="color:var(--dim)">{t.note}</div></a>
        ))}
      </div>
      <div class="row" style="margin-top:16px">
        <span class="chip">{s.packVersion ? `Pack ${s.packHazards ?? '?'} hazards` : 'Pack not loaded'}</span>
        <a href="/drives">My drives</a>
        <a href="/check">Pre-flight</a>
        <a href="/debug">Debug</a>
      </div>
    </div>
  );
}
