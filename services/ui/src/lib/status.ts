import { runLabel } from './group.ts';

export type WaitingItem = {
  text: string;
  buttons: string[];
  answer: string | null;
  reply?: string | null;
  /** optional deadline: ISO date or date-time, or short text */
  due?: string | null;
  /** optional one line of context */
  context?: string | null;
  /** optional identity the assistant gave the item (e.g. a message id) */
  ref?: string | null;
  /** dismissed with the x in the bell: hidden everywhere until the assistant drops it */
  dismissed?: boolean;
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

/** Longest typed reply to an item (the hub's REPLY_MAX): a long paste arrives whole. */
export const REPLY_MAX = 20000;

/** The reply box shows only while the item is still open. */
export const canReply = (item: WaitingItem, pending: string | null, replying: boolean) =>
  !item.answer && !item.reply && !pending && !replying;

export const isOpen = (item: Partial<Pick<WaitingItem, 'answer' | 'reply' | 'dismissed'>>) => !item.answer && !item.reply && !item.dismissed;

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
  /** when the host last wrote its status (the item's time in the bell) */
  at: string | null;
};

/** Every waiting item across hosts, in host order, then item order. Dismissed items are left
 * out (their index still counts). */
export const needsYou = (hosts: StatusHost[]): NeedsEntry[] =>
  hosts.flatMap((h) =>
    (h.status_waiting ?? [])
      .map((item, index) => ({
        host: h.name,
        online: h.online,
        index,
        item,
        key: `${h.name}:${h.status_at}:${index}`,
        at: h.status_at,
      }))
      .filter((e) => !e.item.dismissed),
  );

/** Identity of each open item: host plus text (the hub keeps an answer per item text). */
export const openKeys = (entries: NeedsEntry[]) =>
  entries.filter((e) => isOpen(e.item)).map((e) => `${e.host}\n${e.item.text}`);

/** True when `next` holds an open item that `prev` did not. `prev` null = first load. */
export const arrived = (prev: Set<string> | null, next: string[]) =>
  !!prev && next.some((k) => !prev.has(k));

/** The fields of a message that decide its card style and its place in the bell. */
export type ActionMsg = {
  id: number;
  created_at?: string;
  direction?: string;
  kind?: string;
  reply_to?: number | null;
  /** hub-notify --action: something the user must do; only these feed the bell */
  action?: boolean;
  /** deadline (ISO, UTC); the action leaves the bell once it has passed */
  due?: string | null;
  /** answered, replied to or opened in the bell */
  done_at?: string | null;
  buttons?: string[][] | null;
  form?: unknown;
  select?: unknown;
  answer?: unknown;
  items?: WaitingItem[] | null;
  /** the thread it belongs to; null = none */
  thread_id?: number | null;
};

/** An action still waiting on the user: not done and not past its deadline. */
export const actionOpen = (m: ActionMsg, now = Date.now()) =>
  !!m.action && !m.done_at && !(m.due && Date.parse(m.due) <= now);

export type BellEntry<M extends ActionMsg = ActionMsg> =
  | (NeedsEntry & { kind: 'waiting' })
  | { kind: 'action'; host: string; online: boolean; msg: M; key: string };

export const bellOpen = (e: BellEntry<ActionMsg>) => e.kind === 'action' || isOpen(e.item);

const bellDue = (e: BellEntry<ActionMsg>) => dueTime(e.kind === 'action' ? e.msg.due : e.item.due);

/** The "Needs you" bell: status "Waiting on you" items plus open action messages from every
 * host. Open ones first, soonest deadline first, no deadline last (then host order). */
export function bell<M extends ActionMsg>(hosts: (StatusHost & { actions?: M[] })[], now = Date.now()): BellEntry<M>[] {
  const waiting = needsYou(hosts).map((e) => ({ ...e, kind: 'waiting' as const }));
  const actions = hosts.flatMap((h) =>
    (h.actions ?? [])
      .filter((m) => actionOpen(m, now))
      .map((msg) => ({ kind: 'action' as const, host: h.name, online: h.online, msg, key: `a${msg.id}` })),
  );
  const rank = (e: BellEntry<M>) => (bellOpen(e) ? 0 : 1);
  return [...waiting, ...actions].sort((a, b) => {
    const [da, db] = [bellDue(a), bellDue(b)];
    return rank(a) - rank(b) || (da === db ? 0 : da < db ? -1 : 1);
  });
}

export type BellTab = { host: string; open: number };

/** Tabs of the "Needs you" popup: one per assistant with cards, by name, with its open count.
 * Hosts with no cards get no tab. */
export function bellTabs(entries: BellEntry<ActionMsg>[]): BellTab[] {
  const by = new Map<string, number>();
  for (const e of entries) by.set(e.host, (by.get(e.host) ?? 0) + (bellOpen(e) ? 1 : 0));
  return [...by].map(([host, open]) => ({ host, open })).sort((a, b) => a.host.localeCompare(b.host));
}

/** The chosen tab if it still has cards, else 'all'. */
export const pickBellTab = (saved: string | null, tabs: BellTab[]) =>
  saved && tabs.some((t) => t.host === saved) ? saved : 'all';

/** Cards of a tab: every card for 'all', else that host's. */
export const inBellTab = <E extends { host: string }>(entries: E[], tab: string) =>
  tab === 'all' ? entries : entries.filter((e) => e.host === tab);

/** The chat message a bell card's title jumps to: for an action, the action message itself
 * (the card is a copy of it, not the message it replies to); for a waiting item, its `ref` when
 * that is a message id ("1458", "#w1458"), else none. */
export function bellTarget(e: BellEntry<ActionMsg>): number | null {
  if (e.kind === 'action') return e.msg.id;
  const m = /^#?w?(\d+)$/.exec(e.item.ref?.trim() ?? '');
  return m ? Number(m[1]) : null;
}

/** The time a bell card shows: an action's message time, a waiting item's status time. */
export const bellTime = (e: BellEntry<ActionMsg>): string | null =>
  (e.kind === 'action' ? e.msg.created_at : e.at) || null;

/** Identity of each open bell entry, for the pulse when a new one arrives. */
export const bellKeys = (entries: BellEntry<ActionMsg>[]) =>
  entries.filter(bellOpen).map((e) => (e.kind === 'action' ? `#${e.msg.id}` : `${e.host}\n${e.item.text}`));

/** Card style of an assistant message: an action (amber, bell badge), an inline question
 * (buttons, list, form or items without --action: soft grey), or plain. */
export const cardKind = (m: ActionMsg): 'action' | 'question' | 'plain' =>
  m.action ? 'action' : m.buttons?.length || m.form || m.select || m.items?.length ? 'question' : 'plain';

/** Answered: a choice was sent, every item answered, the user replied, or (actions) done. */
export const msgAnswered = (m: ActionMsg, replied: boolean) =>
  !!m.answer || replied || !!m.done_at || (!!m.items?.length && !m.items.some(isOpen));

const ITEM_ANSWERS = ['item', 'item_reply'];

/** Ids of assistant messages the user replied to (taps on buttons reply too). An item answer
 * covers one item only: msgAnswered counts the items itself. */
export const repliedIds = (list: ActionMsg[]) =>
  new Set(
    list
      .filter((m) => m.direction === 'in' && m.kind !== 'peer' && !ITEM_ANSWERS.includes(m.kind ?? '') && m.reply_to)
      .map((m) => m.reply_to!),
  );

/** The item an item answer replies to, for its quote: the only item of the quoted message
 * answered with that text (none when two items got the same answer). */
export function answeredItem(m: { kind?: string; text?: string }, quoted?: { items?: MsgItem[] | null }) {
  if (!ITEM_ANSWERS.includes(m.kind ?? '')) return undefined;
  const hits = (quoted?.items ?? []).filter((i) => (m.kind === 'item' ? i.answer : i.reply) === m.text);
  return hits.length === 1 ? hits[0] : undefined;
}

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

function isoDate(value: string): { at: Date; timed: boolean } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})([T ]\d{2}:\d{2}.*)?$/.exec(value);
  if (!m) return null;
  const [y, mo, d] = [+m[1], +m[2] - 1, +m[3]];
  const day = new Date(y, mo, d, 23, 59, 59); // a date alone is due by the end of that day
  if (day.getMonth() !== mo || day.getDate() !== d) return null; // 2026-13-45 would roll over
  const at = m[4] ? new Date(value.replace(' ', 'T')) : day;
  return Number.isNaN(at.getTime()) ? null : { at, timed: !!m[4] };
}

/** A deadline as a time to sort by: ISO date or date-time; Infinity for none or short text. */
export const dueTime = (due: string | null | undefined) => (due && isoDate(due.trim())?.at.getTime()) || Infinity;

function isoDue(value: string, now: number): { label: string; over: boolean } | null {
  const parsed = isoDate(value);
  if (!parsed) return null;
  const { at, timed } = parsed;
  const year = at.getFullYear() !== new Date(now).getFullYear() ? ` ${at.getFullYear()}` : '';
  const time = timed ? ` ${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}` : '';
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
/** A placeholder bullet like "Nothing in flight", "Nothing active" or "None": not real work.
 * "Nothing" plus up to three words, so new wordings do not turn an idle host into a waiting one. */
const IDLE_ITEM = /^(?:nothing(?:\s+[a-z]+){0,3}|none|idle|-|—)\.?$/i;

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
    const item = line.replace(/^\s*(?:[•·▪◦‣*-]|\d+[.)])\s*/, '').trim();
    if (!IDLE_ITEM.test(noEmoji(item))) items.push(item);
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

const LINE_MAX = 160;
const clip = (s: string) => (s.length > LINE_MAX ? `${s.slice(0, LINE_MAX - 1)}…` : s);

export type HostLine = {
  kind: 'step' | 'waiting' | 'done' | 'state';
  text: string;
  more: number;
  /** the text is a scheduled job (the master runs one, or the last finished run): muted, clock */
  sched?: true;
  /** work subagents running: shown as the number and a bot icon before the text, which is then
   * the newest one's task cut to a few words */
  agents?: number;
};

const AGENT_WORDS = 5;
const shortTask = (s: string) => s.split(' ').slice(0, AGENT_WORDS).join(' ');

type LineAgent = { id?: string; kind?: string; description?: string };

/** The subagents doing real work, in the order the header chips list them: scheduled jobs are
 * left out. Their number is the subagent count on every surface. */
export const workAgents = <A extends { kind?: string }>(h: { agents?: { active?: A[] } }): A[] =>
  (h.agents?.active ?? []).filter((a) => a.kind !== 'scheduled');

/** Dot color per host state, the same in the sidebar and the status line. */
export const stateDot = (state: string) =>
  ({ busy: 'bg-busy', working: 'bg-busy', compacting: 'bg-compact', idle: 'bg-idle', offline: 'bg-line' })[state] ??
  'bg-mute/60';

/** How long a pinned "Working on" item outranks the live activity while the host is busy. The
 * assistant rewrites its status only now and then, so an older pin would freeze the line. */
export const PIN_FRESH_MS = 5 * 60_000;

/** The one line that says what a host is doing, shown in the sidebar, the chat header pill and
 * the status line above the composer, so they never disagree. Busy or working = the current
 * step (first "Working on" item while the pin is fresh; else, while any work, the subagent count
 * with the newest one's task in a few words, else what the master does now, falling back to
 * the older pin). Waiting on the user = the first open "Needs you" item, else the
 * "Working on" item. Idle = the last "Done" item, else the last finished subagent.
 * The state label only when there is nothing more specific. */
export function hostLine(
  h: {
    status_html?: string | null;
    status_at?: string | null;
    status_waiting?: WaitingItem[] | null;
    activity?: { now?: string; kind?: string };
    agents?: { active?: LineAgent[]; finished?: LineAgent[] };
  },
  state: string,
  now = Date.now(),
): HostLine {
  const fallback: HostLine = { kind: 'state', text: state, more: 0 };
  if (state === 'offline' || state === 'compacting' || state === 'unknown') return fallback;
  const open = (h.status_waiting ?? []).filter(isOpen);
  const working = workingOnTitle(h.status_html);
  const ask = open.length ? noEmoji(open[0].text) : '';
  if (state === 'busy' || state === 'working') {
    // NaN (no status_at) is never fresh; a pin slightly ahead of this clock still is
    const fresh = now - Date.parse(h.status_at ?? '') < PIN_FRESH_MS;
    if (working && fresh) return { kind: 'step', text: clip(working.title), more: working.more };
    // no fresh "Working on" item: subagents at work are summed up (the master's own tool line
    // flips around while they run), else the live activity
    const work = workAgents(h);
    if (work.length) {
      const task = work.map((a) => noEmoji(a.description ?? '')).filter(Boolean).at(-1) ?? '';
      return { kind: 'step', text: clip(shortTask(task)), more: 0, agents: work.length };
    }
    const sched = h.activity?.kind === 'scheduled';
    const act = state === 'busy' ? noEmoji(h.activity?.now ?? '') : '';
    if (act) return { kind: 'step', text: clip(act), more: 0, ...(sched ? { sched: true as const } : {}) };
    if (working) return { kind: 'step', text: clip(working.title), more: working.more };
  }
  if (ask && state !== 'busy' && state !== 'working') return { kind: 'waiting', text: clip(ask), more: open.length - 1 };
  if (state === 'waiting' && working) return { kind: 'waiting', text: clip(working.title), more: working.more };
  if (state === 'idle') {
    const done = workingOnItems(h.status_html, /done/i).map(noEmoji).filter(Boolean);
    if (done.length) return { kind: 'done', text: clip(done[done.length - 1]), more: 0 };
    // no "Done" item: the newest finished subagent, work before scheduled runs
    const finished = h.agents?.finished ?? [];
    const last = finished.find((a) => a.kind !== 'scheduled') ?? finished[0];
    const name = last?.description || last?.id || '';
    const text = noEmoji(last?.kind === 'scheduled' ? runLabel(name) : name);
    if (text) return { kind: 'done', text: clip(text), more: 0, ...(last?.kind === 'scheduled' ? { sched: true as const } : {}) };
  }
  return fallback;
}

/** What the status card shows instead of the pin while work subagents run, so an old "Idle" pin
 * never stands next to running work: the goal (the "Working on" items of a pin written at most
 * PIN_FRESH_MS before the oldest running subagent started, or later) and each subagent's task in a
 * few words, in chip order. Null when no work subagent runs. */
export function inFlight(h: {
  status_html?: string | null;
  status_at?: string | null;
  agents?: { active?: (LineAgent & { started_at?: string | null })[] };
}): { goal: string[]; count: number; tasks: string[] } | null {
  const work = workAgents(h);
  if (!work.length) return null;
  const starts = work.map((a) => Date.parse(a.started_at ?? '')).filter(Number.isFinite);
  const pinAt = Date.parse(h.status_at ?? '');
  const current = Number.isFinite(pinAt) && (!starts.length || pinAt >= Math.min(...starts) - PIN_FRESH_MS);
  const goal = current ? workingOnItems(h.status_html).map(noEmoji).filter(Boolean) : [];
  const tasks = work.map((a) => shortTask(noEmoji(a.description ?? ''))).filter(Boolean);
  return { goal, count: work.length, tasks };
}

/** What the chat header pill shows instead of the state word: the host line while there is
 * work in flight or the host waits (an idle host keeps the word plus its bell). */
export const pillLine = (line: HostLine, state: string): HostLine | null =>
  line.kind === 'step' || (line.kind === 'waiting' && state === 'waiting') ? line : null;

/** How long a host sits idle before its pinned "Working on" line is shown as stale. */
export const IDLE_STALE_MS = 5 * 60_000;

/** The host shows as idle and nothing happened for IDLE_STALE_MS: no master activity, no
 * finished subagent and no status update since. Its "Working on" line is then likely out of
 * date. False when no time is known. */
export function workingOnStale(
  h: {
    status_at?: string | null;
    activity?: { last?: { at?: string | null } };
    agents?: { finished?: { last_at?: string | null }[] };
  },
  state: string,
  now = Date.now(),
): boolean {
  if (state !== 'idle') return false;
  const times = [h.status_at, h.activity?.last?.at, ...(h.agents?.finished ?? []).map((a) => a.last_at)]
    .map((t) => Date.parse(t ?? ''))
    .filter((t) => !Number.isNaN(t));
  return times.length > 0 && now - Math.max(...times) >= IDLE_STALE_MS;
}

const STALE_TAG =
  '<span class="ml-1.5 rounded bg-line/60 px-1 py-px align-middle text-[9.5px] font-medium tracking-wide text-mute" title="Idle for 5+ minutes, this may be out of date">stale</span>';

/** The pinned status HTML with its "Working on" section greyed and a "stale" tag after the
 * heading. Lines split on newlines or <br>; the section is the heading line plus the bullets
 * under it, as in workingOnItems. Unchanged when there is no such heading. */
export function markWorkingOnStale(html: string): string {
  const parts = html.split(/(\n|<br\s*\/?>)/i); // lines at even indexes, separators between
  const text = (i: number) => parts[i].replace(/<[^>]+>/g, '').replace(/&nbsp;/g, ' ');
  let start = -1;
  for (let i = 0; i < parts.length; i += 2) {
    if (/working on/i.test(text(i)) && !BULLET.test(text(i))) {
      start = i;
      break;
    }
  }
  if (start < 0) return html;
  let end = start;
  for (let i = start + 2; i < parts.length; i += 2) {
    if (!text(i).trim()) continue;
    if (!BULLET.test(text(i))) break;
    end = i;
  }
  for (let i = start; i <= end; i += 2) {
    if (parts[i].trim()) parts[i] = `<span class="opacity-50" data-stale>${parts[i]}</span>`;
  }
  parts[start] += STALE_TAG;
  return parts.join('');
}
