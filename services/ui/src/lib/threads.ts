import type { Msg, Thread, View } from './types';

export const TITLE_MAX = 60;
/** the hub's limits for a thread's pins: characters of text and title, pins per thread */
export const PIN_MAX = 1000;
export const PIN_TITLE_MAX = 80;
export const PIN_COUNT = 12;

/** Pin ids with the one at `from` moved to `to` (clamped to the list). */
export function movePin(ids: readonly number[], from: number, to: number): number[] {
  const out = [...ids];
  if (from < 0 || from >= out.length) return out;
  const [id] = out.splice(from, 1);
  out.splice(Math.min(Math.max(to, 0), out.length), 0, id);
  return out;
}

/** The summary a thread tab shows under the status line: its text and when the assistant wrote
 * it; none for an empty summary or a thread not loaded. */
export function summaryOf(t: Pick<Thread, 'summary' | 'summary_at'> | undefined): { text: string; at: string | null } | null {
  const text = t?.summary?.trim();
  return text ? { text, at: t?.summary_at || null } : null;
}

/** "1 pin", "3 pins" */
export const pinCount = (n: number) => `${n} ${n === 1 ? 'pin' : 'pins'}`;

/** The message belongs in the open tab ('all': no tab yet, the host has no threads loaded). */
export function inView(m: Pick<Msg, 'thread_id'>, view: View): boolean {
  return view === 'all' || m.thread_id === view;
}

/** Where a click on a t<id> ref goes: that tab, or when it is the open one, its latest message. */
export function threadRefTarget(open: View, id: number, msgs: Pick<Msg, 'id'>[]): { view: number } | { msg: number } | null {
  if (open !== id) return { view: id };
  const last = msgs.at(-1);
  return last ? { msg: last.id } : null;
}

/** Query part for the messages request of a tab ('' while there is none). */
export function viewQuery(view: View): string {
  return view === 'all' ? '' : `&thread=${view}`;
}

/** The tab a host opens when none is picked or the picked one is gone: its Inbox, else the first
 * thread ('all' while it has none). */
export function defaultView(threads: Pick<Thread, 'id' | 'inbox'>[]): View {
  return (threads.find((t) => t.inbox) ?? threads[0])?.id ?? 'all';
}

/** Strip order: the Inbox first, then the rest as given. */
export function inboxFirst<T extends Pick<Thread, 'inbox'>>(threads: T[]): T[] {
  return [...threads.filter((t) => t.inbox), ...threads.filter((t) => !t.inbox)];
}

/** Latest activity first (an empty thread counts from its creation); the newer thread breaks ties. */
export function sortThreads(threads: Thread[]): Thread[] {
  const at = (t: Thread) => new Date(t.last_at || t.created_at).getTime();
  return [...threads].sort((a, b) => at(b) - at(a) || b.id - a.id);
}

/** Title as the hub stores it: one line, [ ] become ( ) (they would break the assistant's tags), at most 60 characters. */
export function cleanTitle(title: string): string {
  const one = title.split(/\s+/).filter(Boolean).join(' ').replace(/\[/g, '(').replace(/\]/g, ')');
  return Array.from(one).slice(0, TITLE_MAX).join('').trim();
}

/** Threads a thread can be merged into: every other one, in strip order. */
export function mergeTargets(threads: Thread[], from: number | number[]): Thread[] {
  const skip = Array.isArray(from) ? from : [from];
  return threads.filter((t) => !skip.includes(t.id));
}

/** What a merge does, shown above its Merge button. */
export function mergeNote(from: Pick<Thread, 'title' | 'count'>[], into: Pick<Thread, 'title'>): string {
  const count = from.reduce((n, t) => n + t.count, 0);
  const n = count === 1 ? '1 message moves' : `${count} messages move`;
  const names = from.map((t) => `"${t.title}"`).join(', ');
  return `${n} from ${names} into "${into.title}", ${names} ${from.length === 1 ? 'is' : 'are'} removed.`;
}

/** The host's thread a suggested name lands in (the same title, ignoring case), if any. */
export function groupTarget<T extends Pick<Thread, 'title'>>(threads: T[], name: string): T | undefined {
  const key = cleanTitle(name).toLocaleLowerCase();
  return key ? threads.find((t) => t.title.toLocaleLowerCase() === key) : undefined;
}

/** The picked threads of a suggestion that move (the target stays), and whether it can merge:
 * a name and two threads at least, counting the target (one thread into a new name is a rename). */
export function groupPlan<T extends Pick<Thread, 'id' | 'title'>>(picked: T[], name: string, threads: T[]): { sources: T[]; target: T | undefined; ok: boolean } {
  const target = groupTarget(threads, name);
  const sources = picked.filter((t) => t.id !== target?.id);
  return { sources, target, ok: !!cleanTitle(name) && sources.length > 0 && sources.length + (target ? 1 : 0) >= 2 };
}

/** What merging a suggestion does, shown above its Merge button. */
export function groupNote(sources: Pick<Thread, 'title' | 'count'>[], name: string, target?: Pick<Thread, 'title'>): string {
  const into = target ? target.title : cleanTitle(name);
  return mergeNote(sources, { title: into }) + (target ? '' : ` "${into}" is a new thread.`);
}

/** What the delete dialog says about the thread: its title and how many messages go with it. */
export function deleteNote(t: Pick<Thread, 'title' | 'count' | 'inbox'>): string {
  if (!t.count) return `"${t.title}" has no messages.`;
  const [n, it] = t.count === 1 ? ['1 message', 'it'] : [`${t.count} messages`, 'them'];
  if (t.inbox) return `"${t.title}" has ${n}. Delete ${it} with the Inbox, or move ${it} to other threads first. Deleted messages and their files cannot be restored.`;
  return `"${t.title}" has ${n}. Delete ${it} with the thread, or keep ${it} in the Inbox. Deleted messages and their files cannot be restored.`;
}

/** The list without the deleted messages (the same list when none of them is in it). */
export function dropMessages<T extends { id: number }>(list: T[], ids: number[]): T[] {
  const gone = new Set(ids);
  return list.some((m) => gone.has(m.id)) ? list.filter((m) => !gone.has(m.id)) : list;
}

/** ⌘/Ctrl + A outside text fields opens the Inbox tab (inside one it still selects all). */
export function isInboxShortcut(
  e: Pick<KeyboardEvent, 'key' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'altKey'>,
  editing: boolean,
): boolean {
  return !editing && (e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'a';
}

/** Unseen assistant messages in a thread: newer than what this device saw in its tab; a tab never
 * opened here falls back to the host's read marker. */
export function hasNew(t: Pick<Thread, 'last_out_id'>, seenId: number | undefined, lastReadId: number): boolean {
  return (t.last_out_id ?? 0) > (seenId ?? lastReadId);
}

/** Saved tab of a host (localStorage text), 'all' (the default tab) when missing, unreadable or the
 * old All or Unsorted tab. */
export function parseView(saved: string | null): View {
  const n = Number(saved);
  return Number.isInteger(n) && n > 0 ? n : 'all';
}

/** A thread's stats after a live message: a new one moves its last ids and count, an update or an
 * older (moved) message leaves them (the hub sends the full list after a move). */
export function bumpThread(t: Thread, m: Pick<Msg, 'id' | 'direction' | 'created_at'>): Thread {
  if (m.id <= (t.last_id ?? 0)) return t;
  return {
    ...t,
    last_id: m.id,
    last_out_id: m.direction === 'out' ? m.id : t.last_out_id,
    last_at: m.created_at,
    count: t.count + 1,
  };
}
