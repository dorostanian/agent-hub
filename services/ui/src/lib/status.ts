export type WaitingItem = {
  text: string;
  buttons: string[];
  answer: string | null;
  reply?: string | null;
  /** optional deadline: ISO date or date-time, or short text */
  due?: string | null;
  /** optional one line of context */
  context?: string | null;
};

/** How a "Waiting on you" button looks: the chosen one, dimmed others once answered, or a
 * tap in flight (`pending`, the label being sent) that locks the item until the hub confirms.
 * A typed reply (sent or in flight) dims all buttons. */
export function buttonState(
  item: WaitingItem,
  label: string,
  pending: string | null,
  replying = false,
): 'chosen' | 'dim' | 'idle' {
  if (item.reply || replying) return 'dim';
  const picked = item.answer ?? pending;
  if (!picked) return 'idle';
  return picked === label ? 'chosen' : 'dim';
}

/** The reply box shows only while the item is still open. */
export const canReply = (item: WaitingItem, pending: string | null, replying: boolean) =>
  !item.answer && !item.reply && !pending && !replying;

export const isOpen = (item: WaitingItem) => !item.answer && !item.reply;

/** An item inside a message (hub-notify --items): a waiting item with an optional reply box. */
export type MsgItem = WaitingItem & { input?: boolean; html?: string };

/** Message items show a reply box only when the assistant asked for one (`input`). */
export const itemReplyBox = (item: MsgItem, pending: string | null, replying: boolean) =>
  !!item.input && canReply(item, pending, replying);

type StatusHost = { name: string; online: boolean; status_at: string | null; status_waiting?: WaitingItem[] };

export type NeedsEntry = {
  host: string;
  online: boolean;
  /** position in that host's status_waiting, as the tap and reply endpoints expect */
  index: number;
  item: WaitingItem;
  /** changes when the host replaces its status, so per-item UI state starts fresh */
  key: string;
};

/** Every waiting item across hosts, in host order, then item order. */
export const needsYou = (hosts: StatusHost[]): NeedsEntry[] =>
  hosts.flatMap((h) =>
    (h.status_waiting ?? []).map((item, index) => ({
      host: h.name,
      online: h.online,
      index,
      item,
      key: `${h.name}:${h.status_at}:${index}`,
    })),
  );

/** Identity of each open item: host plus text (the hub keeps an answer per item text). */
export const openKeys = (entries: NeedsEntry[]) =>
  entries.filter((e) => isOpen(e.item)).map((e) => `${e.host}\n${e.item.text}`);

/** True when `next` holds an open item that `prev` did not. `prev` null = first load. */
export const arrived = (prev: Set<string> | null, next: string[]) =>
  !!prev && next.some((k) => !prev.has(k));

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MONTH =
  'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?';
const WEEKDAY = 'mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?';
const TIME = '\\d{1,2}(?::\\d{2})?\\s?(?:am|pm)|\\d{1,2}:\\d{2}';
const DATE =
  `\\d{1,2}(?:st|nd|rd|th)?\\s+(?:${MONTH})|(?:${MONTH})(?:\\s+\\d{1,2}(?:st|nd|rd|th)?)?|(?:next\\s+)?(?:${WEEKDAY})` +
  '|today|tonight|tomorrow|end of (?:day|week|month)|eod|eow|\\d{4}-\\d{2}-\\d{2}|\\d{1,2}/\\d{1,2}(?:/\\d{2,4})?';
// "by 31 Oct", "due Friday 17:00", "before tomorrow", "deadline: 2026-10-31", "by 5pm"
const DUE_RE = new RegExp(
  `\\b(?:by|due(?:\\s+(?:by|on))?|before|until|till|deadline:?|expires(?:\\s+on)?)\\s+` +
    `((?:${DATE})(?![a-z])(?:,?\\s+(?:at\\s+)?(?:${TIME}))?(?:\\s+\\d{4})?|${TIME})(?![a-z\\d])`,
  'i',
);

function isoDue(value: string, now: number): { label: string; over: boolean } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})([T ]\d{2}:\d{2}.*)?$/.exec(value);
  if (!m) return null;
  const [y, mo, d] = [+m[1], +m[2] - 1, +m[3]];
  const day = new Date(y, mo, d, 23, 59, 59); // a date alone is due by the end of that day
  if (day.getMonth() !== mo || day.getDate() !== d) return null; // 2026-13-45 would roll over
  const at = m[4] ? new Date(value.replace(' ', 'T')) : day;
  if (Number.isNaN(at.getTime())) return null;
  const year = at.getFullYear() !== new Date(now).getFullYear() ? ` ${at.getFullYear()}` : '';
  const time = m[4] ? ` ${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}` : '';
  return { label: `${at.getDate()} ${MONTHS[at.getMonth()]}${year}${time}`, over: at.getTime() < now };
}

/** The deadline to show on a card: the item's `due` field, else one written in the text
 * ("... by 31 Oct"). A deadline at the very end of the text moves into the chip. `over` only
 * for ISO deadlines that have passed. */
export function dueOf(item: WaitingItem, now = Date.now()): { text: string; due: string | null; over: boolean } {
  const given = item.due?.trim();
  if (given) {
    const iso = isoDue(given, now);
    return { text: item.text, due: iso?.label ?? given, over: iso?.over ?? false };
  }
  const m = DUE_RE.exec(item.text);
  if (!m) return { text: item.text, due: null, over: false };
  const head = item.text.slice(0, m.index).replace(/[\s,;:·(–—-]+$/, '');
  const atEnd = /^[\s.!)]*$/.test(item.text.slice(m.index + m[0].length));
  return { text: atEnd && head ? head : item.text, due: m[1], over: false };
}

const BULLET = /^\s*(?:[•·▪◦‣*-]|\d+[.)])\s*\S/;

/** Items listed under the "Working on" heading of a pinned status (HTML or plain text), as
 * plain text with the bullet removed. The section runs until the next non-empty line that is
 * not a bullet ("•", "-", "1." or an <li>), which is taken as the next heading. */
export function workingOnItems(html: string | null | undefined, heading = /working on/i): string[] {
  if (!html) return [];
  const text = html
    .replace(/<li\b[^>]*>/gi, '\n• ')
    .replace(/<br\s*\/?>|<\/(?:p|div|li|ul|ol|h\d)>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&amp;/g, '&');
  const lines = text.split('\n');
  const start = lines.findIndex((l) => heading.test(l) && !BULLET.test(l));
  if (start < 0) return [];
  const items: string[] = [];
  for (const line of lines.slice(start + 1)) {
    if (!line.trim()) continue;
    if (!BULLET.test(line)) break;
    items.push(line.replace(/^\s*(?:[•·▪◦‣*-]|\d+[.)])\s*/, '').trim());
  }
  return items;
}

/** Number of "Working on" items. 0 when the section is missing or empty. */
export const workingOnCount = (html: string | null | undefined) => workingOnItems(html).length;

/** Short title of what a host is working on: the first "Working on" item without emoji, plus
 * how many more items follow. null when there is none (or it is only emoji). */
export function workingOnTitle(html: string | null | undefined): { title: string; more: number } | null {
  const items = workingOnItems(html);
  if (!items.length) return null;
  const title = noEmoji(items[0]);
  return title ? { title, more: items.length - 1 } : null;
}

const noEmoji = (s: string) =>
  s
    .replace(/[\p{Extended_Pictographic}\p{Regional_Indicator}\u{FE0F}\u{200D}\u{20E3}\u{1F3FB}-\u{1F3FF}]/gu, '')
    .replace(/\s+/g, ' ')
    .trim();

const SIDEBAR_MAX = 160;
const clip = (s: string) => (s.length > SIDEBAR_MAX ? `${s.slice(0, SIDEBAR_MAX - 1)}…` : s);

export type SidebarLine = { kind: 'step' | 'waiting' | 'done' | 'state'; text: string; more: number };

/** How long a pinned "Working on" item outranks the live activity while the host is busy. The
 * assistant rewrites its status only now and then, so an older pin would freeze the line. */
export const PIN_FRESH_MS = 5 * 60_000;

/** The concrete line under an assistant's name in the sidebar: busy = the current step (first
 * "Working on" item while the pin is fresh; else what the master does now or the running
 * subagent's task, falling back to the older pin), waiting on the user = the first open
 * "Needs you" item, else (idle) the last "Done" item.
 * The state label only when there is nothing more specific. */
export function sidebarLine(
  h: {
    status_html?: string | null;
    status_at?: string | null;
    status_waiting?: WaitingItem[] | null;
    activity?: { now?: string; kind?: string };
    agents?: { active?: { kind?: string; description?: string }[] };
  },
  state: string,
  now = Date.now(),
): SidebarLine {
  const fallback: SidebarLine = { kind: 'state', text: state, more: 0 };
  if (state === 'offline' || state === 'compacting' || state === 'unknown') return fallback;
  const open = (h.status_waiting ?? []).filter(isOpen);
  const working = workingOnTitle(h.status_html);
  const ask = open.length ? noEmoji(open[0].text) : '';
  if (state === 'busy' || state === 'working') {
    // NaN (no status_at) is never fresh; a pin slightly ahead of this clock still is
    const fresh = now - Date.parse(h.status_at ?? '') < PIN_FRESH_MS;
    if (working && fresh) return { kind: 'step', text: clip(working.title), more: working.more };
    // no fresh "Working on" item: the live activity, else the task of the first working subagent
    const agents = (h.agents?.active ?? []).filter((a) => a.kind !== 'scheduled' && a.description);
    const act = state === 'busy' ? noEmoji(h.activity?.now ?? '') : '';
    const live = act || noEmoji(agents[0]?.description ?? '');
    if (live) return { kind: 'step', text: clip(live), more: act ? 0 : agents.length - 1 };
    if (working) return { kind: 'step', text: clip(working.title), more: working.more };
  }
  if (ask && state !== 'busy' && state !== 'working') return { kind: 'waiting', text: clip(ask), more: open.length - 1 };
  if (state === 'waiting' && working) return { kind: 'waiting', text: clip(working.title), more: working.more };
  if (state === 'idle') {
    const done = workingOnItems(h.status_html, /done/i).map(noEmoji).filter(Boolean);
    return done.length ? { kind: 'done', text: clip(done[done.length - 1]), more: 0 } : fallback;
  }
  return fallback;
}
