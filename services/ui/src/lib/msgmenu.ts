import type { Msg } from './types';
import { isProgress } from './worker.ts';

/** Actions of the message context menu (right-click, long-press or the ⋯ button), default order. */
export const ACTIONS = ['reply', 'answer', 'copy', 'speak', 'select', 'forward', 'move', 'pin', 'copy-id', 'delete'] as const;
export type MenuAction = (typeof ACTIONS)[number];

export const LABELS: Record<MenuAction, string> = {
  reply: 'Reply',
  answer: 'Go to answer',
  copy: 'Copy text',
  speak: 'Read aloud',
  select: 'Select text',
  forward: 'Forward',
  move: 'Move to thread',
  pin: 'Pin to thread',
  'copy-id': 'Copy message id',
  delete: 'Delete row',
};

/** Hub-wide menu setting: actions in display order, each on or off. Empty = defaults. */
export type MenuPref = { action: string; on: boolean };

const NAMED: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };

/** Block tags: their edges are line breaks in plain text, so "title</b><table>" or "</blockquote>next" keep their words apart. */
const BLOCK = /<\/?(?:p|li|tr|table|blockquote|pre|div)\b[^>]*>/gi;

/** Plain text of rendered message HTML: <br> and block edges become line breaks, table cells spaces, tags go, entities are decoded. */
export function htmlText(html: string): string {
  return html
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(BLOCK, '\0')
    .replace(/<\/t[dh]>(?=\s*<t[dh]\b)/gi, ' ')
    .replace(/<[^>]*>/g, '')
    .replace(/\n?\0[\0\n]*/g, '\n')
    .replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (all, e: string) => {
      if (e[0] !== '#') return NAMED[e.toLowerCase()] ?? all;
      const code = e[1] === 'x' || e[1] === 'X' ? parseInt(e.slice(2), 16) : Number(e.slice(1));
      return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : all;
    })
    .trim();
}

/** What the user reads in the bubble: the rendered HTML as text, else the raw text (voice transcript). */
export function messageText(m: Pick<Msg, 'html' | 'text'>): string {
  return htmlText(m.html ?? '') || (m.text ?? '').trim();
}

/** One-line preview of an assistant-to-assistant message for its collapsed row. */
export function peerPreview(m: Pick<Msg, 'html' | 'text' | 'images'>): string {
  return messageText(m).replace(/\s+/g, ' ') || (m.images?.length ? '(photo)' : '');
}

/** Id as the assistants see it: `p<id>` for assistant-to-assistant messages, else `w<id>`. */
export function msgRef(m: Pick<Msg, 'id' | 'kind' | 'peer_ref'>): string {
  return m.kind === 'peer' ? `p${m.peer_ref ?? m.id}` : `w${m.id}`;
}

export type MenuEnv = {
  /** touch device: offers "Select text" (bubbles are not selectable by default there) */
  touch: boolean;
  /** the browser can read aloud */
  tts: boolean;
  /** number of other assistants to forward to */
  others: number;
  /** assistant replies known for this message ("Go to answer" on the user's own messages) */
  answers?: number;
};

/** Menu items that make sense for this message, in display order. */
export function menuActions(m: Msg, env: MenuEnv): MenuAction[] {
  const text = messageText(m) !== '';
  const real = m.id > 0; // not an optimistic, unsent bubble
  const mine = m.direction === 'in' && m.kind !== 'peer';
  const out: MenuAction[] = [];
  if (real) out.push('reply');
  if (real && mine && (env.answers ?? 0) > 0) out.push('answer');
  if (text) out.push('copy');
  // own words and messages that already carry audio need no read-aloud
  if (text && env.tts && !mine && !m.audio_url) out.push('speak');
  if (text && env.touch) out.push('select');
  if (real && text && env.others > 0) out.push('forward');
  if (real) out.push('move');
  // the thread's pinned message, shown above its messages
  if (real && text && m.thread_id) out.push('pin');
  if (real) out.push('copy-id');
  // a subagent's progress row (the user's and the assistant's messages stay)
  if (real && isProgress(m)) out.push('delete');
  return out;
}

/** Saved prefs over the known actions: saved order first (unknown ones dropped), new actions appended, on. */
export function normalizePrefs(prefs: MenuPref[]): { action: MenuAction; on: boolean }[] {
  const known = (a: string): a is MenuAction => (ACTIONS as readonly string[]).includes(a);
  const out: { action: MenuAction; on: boolean }[] = [];
  for (const p of prefs) if (known(p.action) && !out.some((o) => o.action === p.action)) out.push({ action: p.action, on: p.on });
  for (const a of ACTIONS) if (!out.some((o) => o.action === a)) out.push({ action: a, on: true });
  return out;
}

/** The available actions, in the user's order, without the ones turned off. */
export function applyPrefs(available: MenuAction[], prefs: MenuPref[]): MenuAction[] {
  return normalizePrefs(prefs)
    .filter((p) => p.on && available.includes(p.action))
    .map((p) => p.action);
}

/** Composer prefill when forwarding a message to another assistant (never sent automatically). */
export function forwardText(m: Msg, from: string): string {
  return `[forwarded from ${from} #${msgRef(m)}]\n${messageText(m)}\n\n`;
}

/** An assistant reply and the thread it sits in (null: none, from before the Inbox). */
export type Answer = { id: number; thread_id: number | null };

/** Replies found in the open tab and by the hub (other threads), each once, oldest first. */
export function mergeAnswers(...lists: Answer[][]): Answer[] {
  const byId = new Map(lists.flat().map((a) => [a.id, a]));
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

/** Which reply "Go to answer" opens: the first, then the next one each time on the same message, wrapping. */
export function nextAnswer(last: { id: number; i: number } | null, id: number, n: number): number {
  return last?.id === id && n > 0 ? (last.i + 1) % n : 0;
}

/** Popover position at the pointer, kept inside the viewport (flips above when there is no room below). */
export function placeMenu(x: number, y: number, w: number, h: number, vw: number, vh: number, pad = 8) {
  const left = Math.max(pad, Math.min(x, vw - w - pad));
  const top = y + h + pad <= vh ? y : Math.max(pad, Math.min(y - h, vh - h - pad));
  return { left, top };
}

/** Finger travel that turns a hold into a scroll or swipe instead of a long-press. */
export const HOLD_SLOP = 10;
export const moved = (dx: number, dy: number) => Math.hypot(dx, dy) > HOLD_SLOP;
