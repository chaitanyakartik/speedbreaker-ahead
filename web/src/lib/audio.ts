// Audio for the warner (STACK-LOCAL §3.1, SPEC §7.6). Web Audio for clips (decodeAudioData into memory at Start, so
// nothing needs the network while driving), the browser's speech synthesis as the labelled "placeholder voice" when a
// clip is missing, and a short synthesized chime for Unconfirmed/Fading hazards. One queue: utterances never overlap.
import { getBytes, getJSON } from './api';
import { setStatus } from './status';
import { clipText, isFirstCallClip } from './voice';
import { TIMING } from './timing';

export interface ManifestClip {
  id: string; language?: string; text?: string; voice?: string; engine?: string;
  duration_ms?: number; bytes?: number; sha256?: string; file: string; mime?: string;
}
export interface VoiceManifest { schema: 'sba.voice/1'; engine?: string; clips: ManifestClip[] }

export const MANIFEST_PATH = '/voice/manifest.json';
/** A queued call that waited longer than this is dropped (its spoken distance would be stale). */
const STALE_MS = 6000;

let ctx: AudioContext | null = null;
const buffers = new Map<string, AudioBuffer>();
let manifest: VoiceManifest | null = null;
let mutedUntil = 0;

type Item = { kind: 'clip' | 'speech' | 'chime'; id: string | null; text: string; queuedAt: number };
const queue: Item[] = [];
let busy = false;
let gen = 0; // bumped by stopAll(), so a late onend/watchdog from a stopped item can't release the queue early
let current: { stop: () => void } | null = null;

function nowMs() { return typeof performance !== 'undefined' ? performance.now() : Date.now(); }

/**
 * Call synchronously inside the Start (or "Hear it") click handler, before any await (iOS). Resumes the AudioContext,
 * plays a 1-sample silent buffer, and speaks an empty utterance so speech synthesis is allowed later.
 */
export function unlockAudio(): void {
  try {
    if (!ctx) {
      const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (AC) ctx = new AC();
    }
    if (ctx) {
      void ctx.resume();
      const b = ctx.createBuffer(1, 1, 22050);
      const src = ctx.createBufferSource();
      src.buffer = b; src.connect(ctx.destination); src.start(0);
    }
  } catch { /* no Web Audio: speech only */ }
  try {
    if ('speechSynthesis' in window) {
      const u = new SpeechSynthesisUtterance(' ');
      u.volume = 0;
      window.speechSynthesis.speak(u);
    }
  } catch { /* no speech synthesis */ }
}

export function audioUnlocked(): boolean { return !!ctx && ctx.state === 'running'; }

function resolveFile(file: string): string {
  if (/^https?:\/\//.test(file) || file.startsWith('/')) return file;
  if (file.startsWith('voice/')) return '/' + file;
  return '/voice/' + file;
}

export interface ClipLoad { loaded: number; total: number; engine: string | null; tClipS: number }

/**
 * Fetch the manifest and decode every English clip into memory. With no manifest (clips not rendered yet), returns
 * 0/0 and the voice is the placeholder. Never throws.
 */
export async function loadClips(onProgress?: (loaded: number, total: number) => void): Promise<ClipLoad> {
  let m: VoiceManifest | null = null;
  try {
    const raw = await getJSON<VoiceManifest>(MANIFEST_PATH);
    if (raw && raw.schema === 'sba.voice/1' && Array.isArray(raw.clips)) m = raw;
  } catch { /* no manifest yet */ }
  manifest = m;
  const clips = (m?.clips ?? []).filter((c) => c && c.id && c.file && (!c.language || c.language.startsWith('en')));
  const total = clips.length;
  let loaded = 0;
  setStatus({ clipsLoaded: 0, clipsTotal: total, voiceMode: total ? null : 'placeholder' });
  if (ctx) {
    await Promise.all(clips.map(async (c) => {
      try {
        const bytes = await getBytes(resolveFile(c.file));
        const buf = await ctx!.decodeAudioData(bytes);
        buffers.set(c.id, buf);
        loaded += 1;
        setStatus({ clipsLoaded: loaded });
        onProgress?.(loaded, total);
      } catch { /* this clip falls back to speech */ }
    }));
  }
  setStatus({ voiceMode: loaded > 0 ? 'clips' : 'placeholder' });
  return { loaded, total, engine: m?.engine ?? null, tClipS: tClipFromManifest(m) };
}

/** SPEC §7.2: t_clip = the longest first-call clip's duration_ms; 3.0 s DEFAULT until clips exist. */
export function tClipFromManifest(m: VoiceManifest | null): number {
  const ds = (m?.clips ?? []).filter((c) => isFirstCallClip(c.id) && (!c.language || c.language.startsWith('en'))
    && Number.isFinite(c.duration_ms)).map((c) => c.duration_ms! / 1000);
  return ds.length ? Math.max(...ds) : TIMING.t_clip_default_s;
}

/** What the status strip calls the voice. */
export function voiceLabel(): string {
  if (buffers.size === 0) return 'placeholder voice';
  return manifest?.engine === 'macos-say' ? 'local voice' : 'clips';
}
export function clipsInMemory(): number { return buffers.size; }

export function setMutedUntil(t: number) {
  mutedUntil = t;
  if (t > Date.now()) stopAll();
}
export function mutedFor(): number { return Math.max(0, mutedUntil - Date.now()); }

/** Queue a clip; if it isn't in memory, speak its text (placeholder voice). Dropped while muted. */
export function play(clipId: string, text?: string): void {
  if (mutedFor() > 0) return;
  const t = text ?? clipText(clipId) ?? clipId;
  queue.push({ kind: buffers.has(clipId) ? 'clip' : 'speech', id: clipId, text: t, queuedAt: nowMs() });
  pump();
}

/** The Unconfirmed / Fading chime (SPEC §7.4). */
export function chime(): void {
  if (mutedFor() > 0) return;
  queue.push({ kind: 'chime', id: null, text: 'chime', queuedAt: nowMs() });
  pump();
}

export function stopAll(): void {
  queue.length = 0;
  try { current?.stop(); } catch { /* already stopped */ }
  try { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); } catch { /* none */ }
  current = null;
  busy = false;
  gen += 1;
}

function pump(): void {
  if (busy) return;
  let item: Item | undefined;
  while ((item = queue.shift())) {
    if (nowMs() - item.queuedAt <= STALE_MS) break;
  }
  if (!item) return;
  busy = true;
  let finished = false;
  const myGen = gen;
  const done = () => {
    if (finished || myGen !== gen) return;
    finished = true; busy = false; current = null;
    pump();
  };
  // iOS can suspend the AudioContext (call, Siri, app switch). Playing into a dead context would be silent, so try to
  // resume it and SPEAK this item instead (third overnight review).
  const live = !!ctx && ctx.state === 'running';
  if (ctx && !live) { try { void ctx.resume(); } catch { /* ignore */ } }
  try {
    if (item.kind === 'clip' && live && buffers.has(item.id!)) playBuffer(buffers.get(item.id!)!, done);
    else if (item.kind === 'chime' && live) playChime(done);
    else if (item.kind === 'speech' || item.kind === 'clip') speak(item.text, done);
    else done();
  } catch { done(); }
}

function playBuffer(buf: AudioBuffer, done: () => void) {
  const src = ctx!.createBufferSource();
  src.buffer = buf;
  src.connect(ctx!.destination);
  src.onended = done;
  current = { stop: () => src.stop() };
  src.start();
  setTimeout(done, buf.duration * 1000 + 500); // watchdog
}

function playChime(done: () => void) {
  const c = ctx!;
  const t0 = c.currentTime + 0.01;
  const tones: [number, number][] = [[660, 0], [880, 0.16]]; // two short sine notes
  const nodes: OscillatorNode[] = [];
  for (const [f, dt] of tones) {
    const o = c.createOscillator();
    const g = c.createGain();
    o.type = 'sine'; o.frequency.value = f;
    g.gain.setValueAtTime(0.0001, t0 + dt);
    g.gain.exponentialRampToValueAtTime(0.35, t0 + dt + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dt + 0.25);
    o.connect(g); g.connect(c.destination);
    o.start(t0 + dt); o.stop(t0 + dt + 0.27);
    nodes.push(o);
  }
  current = { stop: () => nodes.forEach((o) => { try { o.stop(); } catch { /* */ } }) };
  setTimeout(done, 500);
}

let enVoice: SpeechSynthesisVoice | null | undefined;
function pickVoice(): SpeechSynthesisVoice | null {
  if (enVoice !== undefined && enVoice !== null) return enVoice;
  try {
    const vs = window.speechSynthesis.getVoices();
    enVoice = vs.find((v) => v.lang === 'en-IN') ?? vs.find((v) => v.lang?.startsWith('en')) ?? null;
  } catch { enVoice = null; }
  return enVoice;
}

const liveUtterances = new Set<SpeechSynthesisUtterance>(); // keep references: Safari GCs utterances and drops onend
function speak(text: string, done: () => void) {
  if (!('speechSynthesis' in window)) { done(); return; }
  setStatus({ voiceMode: buffers.size ? 'clips' : 'placeholder' });
  const u = new SpeechSynthesisUtterance(text);
  const v = pickVoice();
  if (v) u.voice = v;
  u.lang = v?.lang ?? 'en-IN';
  u.rate = 1.0;
  liveUtterances.add(u);
  const fin = () => { liveUtterances.delete(u); done(); };
  u.onend = fin;
  u.onerror = fin;
  current = { stop: () => window.speechSynthesis.cancel() };
  window.speechSynthesis.speak(u);
  // onend is unreliable on some browsers: a watchdog from the text length
  setTimeout(fin, 1500 + text.split(/\s+/).length * 500);
}

/** Re-arm audio after iOS suspended it: call from any user gesture (e.g. the mute tap) and on page show. */
export function resumeAudio(): void {
  try { if (ctx && ctx.state !== 'running') void ctx.resume(); } catch { /* ignore */ }
}
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') resumeAudio(); });
}
