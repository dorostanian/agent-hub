// In-thread filter: all rows, messages only, subagent work only, or one agent's rows;
// kept per thread on this device
import type { Msg } from './types.ts';
import { isAnswer } from './receipts.ts';
import { isProgress, workerName } from './worker.ts';

type Row = Pick<Msg, 'kind' | 'text' | 'reply_to' | 'direction'> & { worker?: string | null; peer?: string | null; created_at?: string };

/** show: 'all' | 'messages' | 'work' | 'agent:<name>'; mine: with work rows, also the request
 *  each agent works on and the assistant's replies to it */
export type RowFilter = { show: string; mine: boolean };

export const ALL: RowFilter = { show: 'all', mine: false };

export const onWork = (f: RowFilter) => f.show === 'work' || f.show.startsWith('agent:');

/** The agent a message was typed to while that agent was selected (its own `worker`). */
export const toAgent = (m: Row) => (m.direction === 'in' && m.worker?.trim()) || null;

export function matches(m: Row, f: RowFilter): boolean {
  if (f.show === 'all') return true;
  if (f.show === 'messages') return !isProgress(m);
  if (f.show === 'work') return isProgress(m) || !!toAgent(m);
  const name = selectedAgent(f);
  return !!name && (workerName(m) === name || toAgent(m) === name);
}

/** The one agent the filter shows, if any: new messages go to it. */
export const selectedAgent = (f: RowFilter) => (f.show.startsWith('agent:') ? f.show.slice(6) : null);

/** The id of the running agent with this name (its description), else null (finished or unknown). */
export function agentId(name: string, running: { id: string; description: string; finished: boolean }[] | undefined): string | null {
  return running?.find((a) => a.description === name && !a.finished)?.id ?? null;
}

/** A shown row; ctx marks the request an agent works on, or the assistant's reply to it. */
export type Shown<T> = { m: T; ctx: 'request' | 'reply' | null };

/** The rows the filter shows, in thread order. With `mine` on a work view, each agent's
 *  request (its progress rows' reply_to) and the assistant's replies to it come along. */
export function filterRows<T extends Row & { id: number }>(list: T[], f: RowFilter): Shown<T>[] {
  const own = f.show === 'all' ? list : list.filter((m) => matches(m, f));
  if (!f.mine || !onWork(f)) return own.map((m) => ({ m, ctx: null }));
  const ids = new Set(own.map((m) => m.id));
  const req = new Set(own.map((m) => m.reply_to).filter((r) => r !== null));
  return list.flatMap((m): Shown<T>[] => {
    if (ids.has(m.id)) return [{ m, ctx: null }];
    if (req.has(m.id) && !isProgress(m)) return [{ m, ctx: 'request' }];
    if (m.reply_to !== null && req.has(m.reply_to) && isAnswer(m)) return [{ m, ctx: 'reply' }];
    return [];
  });
}

/** The agents with progress rows, each with its row count and the time of its latest row
 *  (progress or a message typed to it), that one first; list is in thread order. */
export function agents(list: Row[]): [string, number, string][] {
  const n = new Map<string, number>();
  const last = new Map<string, [number, string]>();
  list.forEach((m, i) => {
    const w = workerName(m);
    if (w) n.set(w, (n.get(w) ?? 0) + 1);
    const a = w ?? toAgent(m);
    if (a) last.set(a, [i, m.created_at ?? '']);
  });
  return [...n].map(([a, c]): [string, number, string] => [a, c, last.get(a)![1]]).sort(([a], [b]) => last.get(b)![0] - last.get(a)![0]);
}

const key = (host: string, view: string | number) => `rowfilter:${host}|${view}`;

export function loadFilter(host: string, view: string | number): RowFilter {
  try {
    const f = JSON.parse(localStorage.getItem(key(host, view)) ?? 'null');
    return f && typeof f.show === 'string' ? { show: f.show, mine: !!f.mine } : ALL;
  } catch {
    return ALL;
  }
}

/** The default (All) drops the stored entry. */
export function saveFilter(host: string, view: string | number, f: RowFilter) {
  try {
    if (f.show === 'all' && !f.mine) localStorage.removeItem(key(host, view));
    else localStorage.setItem(key(host, view), JSON.stringify(f));
  } catch {
    /* private mode */
  }
}

/** Desktop: the thread's agent list collapsed to a rail, kept per device. Phones use a drawer. */
const LIST_KEY = 'agentlist-hidden';

export function loadAgentListHidden(): boolean {
  try {
    return localStorage.getItem(LIST_KEY) === '1';
  } catch {
    return false;
  }
}

export function saveAgentListHidden(hidden: boolean) {
  try {
    if (hidden) localStorage.setItem(LIST_KEY, '1');
    else localStorage.removeItem(LIST_KEY);
  } catch {
    /* private mode */
  }
}

/** Clicking an agent in the list picks it; clicking the picked one again goes back to All. */
export const toggleAgent = (f: RowFilter, name: string): RowFilter =>
  selectedAgent(f) === name ? { show: 'all', mine: f.mine } : { show: `agent:${name}`, mine: f.mine };
