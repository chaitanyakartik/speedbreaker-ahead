import { navigate } from '../app';
// Home for the "user" login (docs/CONTRACTS.md §14): the polished app. Title, one line of purpose, three big cards
// (Live map, Warn, Road map, Navigate) and the Look picker. No survey, no past drives, no tools (app.tsx sends those pages here).
import { useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { HazardIcon, UiIcon } from '../components/icons';
import { ThemePicker } from '../components/ThemePicker';
import { useAuth } from '../lib/auth';
import { NavigateCard } from './navigate';
import { MetricsCard } from './metrics';

const SAFETY_KEY = 'sba.safety.v1';

const CARDS: { stage: 'demo' | 'map' | 'warn' | 'road'; href: string; title: string; note: string }[] = [
  { stage: 'demo', href: '/demo', title: 'Desk demo', note: 'No car? Hear the warnings on a simulated drive' },
  { stage: 'map', href: '/live', title: 'Live map', note: 'Drive and watch bumps appear on the map' },
  { stage: 'warn', href: '/drive', title: 'Warn', note: 'Hear a warning before each speed breaker' },
  { stage: 'road', href: '/roadmap', title: 'Road map', note: 'Every speed breaker mapped on one map' },
];

function CardIcon({ stage }: { stage: 'demo' | 'map' | 'warn' | 'road' }) {
  const t = useTheme();
  if (stage === 'demo') return <UiIcon name="speak" size={36} theme={t} />;
  if (stage === 'map') return <UiIcon name="pin" size={38} theme={t} />;
  if (stage === 'warn') return <UiIcon name="speak" size={36} theme={t} />;
  return <HazardIcon kind="breaker" size={40} theme={t} />;
}

export function UserHome() {
  const { logout } = useAuth();
  const [look, setLook] = useState(false);
  const [safetyOk, setSafetyOk] = useState(() => { try { return localStorage.getItem(SAFETY_KEY) === '1'; } catch { return false; } });
  return (
    <main class="app uh" data-testid="home" data-role="user">
      <header class="uh-head">
        <div class="uh-head__row">
          <h1 class="app-h1">Speed&#8209;Breaker Ahead</h1>
          <button type="button" class="app-iconbtn with-text" aria-expanded={look} onClick={() => setLook(!look)} data-testid="home-look">Look</button>
        </div>
        <p class="uh-purpose">Know where the speed breakers are before you reach them.</p>
      </header>
      {look && <div class="app-drawer"><ThemePicker /></div>}

      {!safetyOk && (
        <div class="app-card uh-safety" role="note">
          Warnings are advice from past drives, not a safety limit. Set up before you move, and obey road signs.
          <button type="button" class="app-btn" onClick={() => { try { localStorage.setItem(SAFETY_KEY, '1'); } catch { /* private */ } setSafetyOk(true); }}>OK</button>
        </div>
      )}

      <nav class="app-stages uh-cards" aria-label="Start">
        {CARDS.map((c) => (
          <a class="app-stage" data-stage={c.stage} href={c.href} data-testid={`stage-${c.stage}`}>
            <span class="app-stage__ic"><CardIcon stage={c.stage} /></span>
            <span class="app-stage__txt"><b>{c.title}</b><span>{c.note}</span></span>
            <span class="app-stage__go" aria-hidden="true" />
          </a>
        ))}
        <NavigateCard />
        <MetricsCard />
      </nav>
      <p class="uh-foot"><a class="uh-logout" href="/settings" onClick={(e) => { e.preventDefault(); navigate('/settings'); }} data-testid="home-settings">Settings</a>{' · '}<button type="button" class="uh-logout" onClick={logout} data-testid="home-logout">Log out</button></p>
    </main>
  );
}
