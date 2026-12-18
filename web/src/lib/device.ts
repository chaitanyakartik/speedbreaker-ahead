// This phone's name (Settings), written into every new drive.json as device_name so "my drives" vs a teammate's are
// easy to tell apart. The id itself comes from recorder.ts deviceId() (random, persistent). Kept in localStorage.
// No recorder import here: recorder.ts imports this file.
export const DEVICE_NAME_KEY = 'sba.device_name.v1';
export const DEVICE_NAME_MAX = 40;

function ls(): Storage | null {
  try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; }
}

/** The phone's name, or null when none is set. */
export function getDeviceName(): string | null {
  try {
    const v = ls()?.getItem(DEVICE_NAME_KEY);
    const t = v ? v.trim() : '';
    return t ? t.slice(0, DEVICE_NAME_MAX) : null;
  } catch { return null; }
}

/** Set (trimmed, max 40 chars) or clear (empty / null) the phone's name. Returns what is stored now. */
export function setDeviceName(name: string | null): string | null {
  const t = (name ?? '').trim().slice(0, DEVICE_NAME_MAX);
  try {
    if (t) ls()?.setItem(DEVICE_NAME_KEY, t); else ls()?.removeItem(DEVICE_NAME_KEY);
  } catch { /* private mode */ }
  return getDeviceName();
}

/** "d_3f9a…" -> "3f9a1c" for display. */
export function shortDeviceId(id: string): string {
  return id.replace(/^d_/, '').slice(0, 6);
}
