import type { Msg, Thread, View } from './types';

export const TITLE_MAX = 60;
/** the hub's limit for a pinned message */
export const PIN_MAX = 1000;

/** The message belongs in the open tab: All shows everything, Unsorted the ones without a thread. */
export function inView(m: Pick<Msg, 'thread_id'>, view: View): boolean {
  if (view === 'all') return true;
  if (view === 'unsorted') return !m.thread_id;
  return m.thread_id === view;
}

/** Query part for the messages request of a tab ('' for All). */
export function viewQuery(view: View): string {
  return view === 'all' ? '' : `&thread=${view === 'unsorted' ? 'none' : view}`;
}

/** Most messages first; ties go to latest activity (an empty thread counts from its creation). */
export function sortThreads(threads: Thread[]): Thread[] {
  return [...threads].sort(
    (a, b) => b.count - a.count || (b.last_at || b.created_at).localeCompare(a.last_at || a.created_at) || b.id - a.id,
  );
}

/** Strip order: threads with unseen assistant messages first, each group keeps its order (most messages first). */
export function unreadFirst(threads: Thread[], isNew: (t: Thread) => boolean): Thread[] {
  return [...threads.filter(isNew), ...threads.filter((t) => !isNew(t))];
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

/** ⌘/Ctrl + A outside text fields opens the All tab (inside one it still selects all). */
export function isAllShortcut(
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

/** Saved tab of a host (localStorage text), 'all' when missing or unreadable. */
export function parseView(saved: string | null): View {
  if (saved === 'unsorted') return 'unsorted';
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
