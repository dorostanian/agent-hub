// Deleting subagent progress rows: one row, or every row of one agent in the thread
import { htmlText } from './msgmenu.ts';
import { isProgress, workerName } from './worker.ts';
import type { Msg } from './types.ts';

type Row = Pick<Msg, 'id' | 'kind' | 'text' | 'html' | 'reply_to'> & { worker?: string | null };

/** What the confirm dialog deletes: one row (with a preview) or all rows of `name` in `thread`. */
export type RowDelete = { host: string; thread: number; name: string; count: number; id?: number; preview?: string };

/** A progress row's text on one line, without the hourglass, at most `max` characters. */
export function rowPreview(m: Pick<Msg, 'html' | 'text'>, max = 120): string {
  const t = (htmlText(m.html ?? '') || m.text || '').replace(/^⏳\s*/, '').replace(/\s+/g, ' ').trim();
  return t.length > max ? `${t.slice(0, max - 1)}…` : t;
}

/** The single row the dialog deletes, or null when `m` is no progress row (or not sent yet). */
export function oneRow(host: string, m: Row & { thread_id?: number | null }): RowDelete | null {
  const name = workerName(m);
  if (!name || m.id <= 0 || !isProgress(m)) return null;
  return { host, thread: m.thread_id ?? 0, name, count: 1, id: m.id, preview: rowPreview(m) };
}

/** Every row of agent `name`: in the open thread, or (in a view across threads) in the thread of
 *  its latest row. Null when it has none. */
export function agentRows(host: string, list: (Row & { thread_id?: number | null })[], name: string, view: number | string): RowDelete | null {
  const rows = list.filter((m) => workerName(m) === name);
  const thread = typeof view === 'number' ? view : rows.at(-1)?.thread_id;
  if (!rows.length || !thread) return null;
  return { host, thread, name, count: rows.filter((m) => typeof view === 'number' || m.thread_id === thread).length };
}

/** The dialog's question. */
export function deleteQuestion(d: Pick<RowDelete, 'name' | 'count' | 'id'>): string {
  if (d.id) return `Delete this row from ${d.name}? This cannot be undone.`;
  return `Delete ${d.count} ${d.count === 1 ? 'row' : 'rows'} from ${d.name}? This cannot be undone.`;
}
