// hub-progress rows: which worker wrote each, a soft color per worker, the request it works on
import type { Msg } from './types.ts';

type Row = Pick<Msg, 'kind' | 'text' | 'reply_to'> & { worker?: string | null };

/** A worker's progress line (a hub notice starting with the hourglass). */
export const isProgress = (m: Row) => m.kind === 'notice' && m.text.startsWith('⏳');

/** The worker's name on a progress row: its subagent description, else `worker w<request>`. */
export function workerName(m: Row): string | null {
  if (!isProgress(m)) return null;
  return m.worker?.trim() || (m.reply_to ? `worker w${m.reply_to}` : 'worker');
}

/** A soft hue per worker name, the same on every row and in the Working bar. */
export function workerHue(name: string): number {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return (h % 12) * 30;
}

/** The request the worker `description` reports on: the reply_to of its newest progress row. */
export function workerRequest(msgs: Row[], description: string): number | null {
  for (let i = msgs.length - 1; i >= 0; i--) {
    const m = msgs[i];
    if (isProgress(m) && m.worker === description && m.reply_to) return m.reply_to;
  }
  return null;
}

/** A progress row right after one of the same worker within `windowMs`: it drops the repeated title row. */
export function sameWorker(prev: (Row & { created_at: string }) | undefined, m: Row & { created_at: string }, windowMs = 10 * 60_000): boolean {
  const name = workerName(m);
  if (!prev || !name || workerName(prev) !== name || prev.reply_to !== m.reply_to) return false;
  const gap = new Date(m.created_at).getTime() - new Date(prev.created_at).getTime();
  return gap >= 0 && gap < windowMs;
}

/** The Summarize subagents button's message: the assistant posts one sectioned summary of the
 * thread's subagents (running and ended), each with its deliverables as links. */
export const summarizeText = (thread: number | string) => `[agents] summarize${typeof thread === 'number' ? ` t${thread}` : ''}`;
