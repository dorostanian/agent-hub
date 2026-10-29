/** Soft "blip" for new assistant messages: WebAudio sine, per-host toggle in localStorage. */

const key = (host: string) => `sound:${host}`;

export function soundOn(host: string): boolean {
  try {
    return localStorage.getItem(key(host)) !== 'off';
  } catch {
    return true;
  }
}

export function setSoundOn(host: string, on: boolean) {
  try {
    localStorage.setItem(key(host), on ? 'on' : 'off');
  } catch {
    /* private mode */
  }
}

/** Play only for live (not history/reconnect), new, assistant-to-user messages,
 * while the app is visible and the host's toggle is on. */
export function shouldPlay(o: { direction: 'in' | 'out'; live: boolean; fresh: boolean; visible: boolean; enabled: boolean }) {
  return o.live && o.fresh && o.direction === 'out' && o.visible && o.enabled;
}

let ctx: AudioContext | null = null;

function audio(): AudioContext | null {
  const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AC) return null;
  ctx ??= new AC();
  return ctx;
}

/** iOS only starts audio after a user gesture: create/resume the context on the first tap or key. */
export function unlockAudio() {
  const unlock = () => {
    const c = audio();
    if (!c) return;
    c.resume().catch(() => {});
    // a silent one-sample buffer fully unlocks iOS Safari
    const src = c.createBufferSource();
    src.buffer = c.createBuffer(1, 1, 22050);
    src.connect(c.destination);
    src.start(0);
    if (c.state === 'running') {
      window.removeEventListener('pointerdown', unlock);
      window.removeEventListener('keydown', unlock);
    }
  };
  window.addEventListener('pointerdown', unlock);
  window.addEventListener('keydown', unlock);
}

export function playBlip() {
  const c = audio();
  if (!c || c.state !== 'running') return;
  const t = c.currentTime;
  const osc = c.createOscillator();
  const gain = c.createGain();
  osc.type = 'sine';
  osc.frequency.setValueAtTime(880, t);
  osc.frequency.exponentialRampToValueAtTime(1320, t + 0.06);
  gain.gain.setValueAtTime(0.0001, t);
  gain.gain.exponentialRampToValueAtTime(0.06, t + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.12);
  osc.connect(gain).connect(c.destination);
  osc.start(t);
  osc.stop(t + 0.13);
}
