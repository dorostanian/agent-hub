/** Voice recorder state machine (pure). The Composer runs the side effects for each action.
 *
 * Touch: hold to record and release to send, or a quick tap (< TAP_MS) to start and another tap to send.
 * Mouse/keyboard: press to start, press again to send.
 * A press while starting never starts a second recorder (getUserMedia is async, and on iOS
 * a second capture mutes the first track, which produced empty recordings). */

export const TAP_MS = 350;
export const MIN_MS = 500;

export type Phase = 'idle' | 'starting' | 'recording';
export type Rec = { phase: Phase; mode: 'hold' | 'tap' | 'toggle'; downAt: number; startedAt: number; stopWhenStarted: boolean };
export type Action = 'start' | 'stop' | 'cancel' | null;

export const initial: Rec = { phase: 'idle', mode: 'toggle', downAt: 0, startedAt: 0, stopWhenStarted: false };

export function press(s: Rec, touch: boolean, now: number): [Rec, Action] {
  if (s.phase === 'idle')
    return [{ ...initial, phase: 'starting', mode: touch ? 'hold' : 'toggle', downAt: now }, 'start'];
  // a press while the mic is still starting cancels (never a second recorder)
  if (s.phase === 'starting') return [{ ...initial }, 'cancel'];
  return [{ ...s, phase: 'idle' }, 'stop'];
}

/** Finger lifted (or the gesture was cancelled by the system, e.g. the iOS permission prompt). */
export function release(s: Rec, now: number): [Rec, Action] {
  if (s.mode !== 'hold' || s.phase === 'idle') return [s, null];
  if (now - s.downAt < TAP_MS) return [{ ...s, mode: 'tap' }, null];
  if (s.phase === 'starting') return [{ ...s, stopWhenStarted: true }, null];
  return [{ ...s, phase: 'idle' }, 'stop'];
}

export function started(s: Rec, now: number): [Rec, Action] {
  if (s.phase !== 'starting') return [s, 'cancel'];
  if (s.stopWhenStarted) return [{ ...initial }, 'cancel'];
  return [{ ...s, phase: 'recording', startedAt: now }, null];
}

export function cancel(s: Rec): [Rec, Action] {
  return [{ ...initial }, s.phase === 'idle' ? null : 'cancel'];
}

export type Key = { key: string; metaKey: boolean; ctrlKey: boolean; shiftKey: boolean; altKey: boolean };

/** Keyboard: ⌘/Ctrl+R starts recording (ignored once started, and never reloads the page; ⌘/Ctrl+Shift+R
 * still does), Enter stops and sends, Escape cancels. `typing` means the key went to another text field,
 * which keeps its own Enter and Escape. Returns the next state, the action, and whether to swallow the key. */
export function key(s: Rec, k: Key, typing: boolean, now: number): [Rec, Action, boolean] {
  const mod = k.metaKey || k.ctrlKey;
  if (mod && !k.shiftKey && !k.altKey && k.key.toLowerCase() === 'r')
    return s.phase === 'idle' ? [...press(s, false, now), true] : [s, null, true];
  if (s.phase === 'idle' || typing) return [s, null, false];
  if (k.key === 'Enter' && !mod && !k.shiftKey && !k.altKey)
    // Enter while the mic is still starting is swallowed: nothing to send yet
    return s.phase === 'recording' ? [...press(s, false, now), true] : [s, null, true];
  if (k.key === 'Escape') return [...cancel(s), true];
  return [s, null, false];
}

/** What to do with a finished recording. */
export function verdict(durationMs: number, size: number, cancelled: boolean): 'send' | 'cancelled' | 'too-short' | 'empty' {
  if (cancelled) return 'cancelled';
  if (durationMs < MIN_MS) return 'too-short';
  if (!size) return 'empty';
  return 'send';
}

/** Audio type: Safari (iOS/macOS) records audio/mp4; others webm/opus. */
export function pickMime(ua: string, supported: (t: string) => boolean): string | undefined {
  const safari = /^((?!chrome|chromium|crios|fxios|edg|android).)*safari/i.test(ua);
  const order = safari
    ? ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm']
    : ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
  return order.find((t) => supported(t));
}
