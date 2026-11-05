/** Voice recorder state machine (pure). The Composer runs the side effects for each action.
 *
 * One behavior for touch, mouse and keyboard: tap (click) to start, tap again to stop and send.
 * There is no hold-to-talk: a press that lasted a little too long used to switch to hold mode and
 * stop on release, so the same tap sometimes recorded and sometimes did not (2026-11-05, w9527).
 * A press while starting cancels and never starts a second recorder (getUserMedia is async, and on
 * iOS a second capture mutes the first track, which produced empty recordings). */

export const MIN_MS = 500;

export type Phase = 'idle' | 'starting' | 'recording';
export type Rec = { phase: Phase; startedAt: number };
export type Action = 'start' | 'stop' | 'cancel' | null;

export const initial: Rec = { phase: 'idle', startedAt: 0 };

export function press(s: Rec): [Rec, Action] {
  if (s.phase === 'idle') return [{ ...initial, phase: 'starting' }, 'start'];
  // a press while the mic is still starting cancels (never a second recorder)
  if (s.phase === 'starting') return [{ ...initial }, 'cancel'];
  return [{ ...s, phase: 'idle' }, 'stop'];
}

export function started(s: Rec, now: number): [Rec, Action] {
  if (s.phase !== 'starting') return [s, 'cancel'];
  return [{ ...s, phase: 'recording', startedAt: now }, null];
}

export function cancel(s: Rec): [Rec, Action] {
  return [{ ...initial }, s.phase === 'idle' ? null : 'cancel'];
}

export type Key = { key: string; metaKey: boolean; ctrlKey: boolean; shiftKey: boolean; altKey: boolean };

/** Keyboard: ⌘/Ctrl+J starts recording (ignored once started), Enter stops and sends, Escape cancels. `typing` means the key went to another text field,
 * which keeps its own Enter and Escape. Returns the next state, the action, and whether to swallow the key. */
export function key(s: Rec, k: Key, typing: boolean): [Rec, Action, boolean] {
  const mod = k.metaKey || k.ctrlKey;
  if (mod && !k.shiftKey && !k.altKey && k.key.toLowerCase() === 'j')
    return s.phase === 'idle' ? [...press(s), true] : [s, null, true];
  if (s.phase === 'idle' || typing) return [s, null, false];
  if (k.key === 'Enter' && !mod && !k.shiftKey && !k.altKey)
    // Enter while the mic is still starting is swallowed: nothing to send yet
    return s.phase === 'recording' ? [...press(s), true] : [s, null, true];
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

/** Composer buttons: Send for typed text or attachments, the mic when nothing is typed or while
 * recording. With attachments the mic stays next to Send: a voice note goes with them. */
export function buttons(phase: Phase, text: boolean, attached: boolean): { send: boolean; mic: boolean } {
  if (phase !== 'idle') return { send: false, mic: true };
  return { send: text || attached, mic: !text || attached };
}
