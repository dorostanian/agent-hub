import type { View } from './types';

/** The tab a search hit opens: its thread, or All for a message in no thread. */
export function hitView(hit: { thread_id: number | null }): View {
  return hit.thread_id ?? 'all';
}

/** Where a hit sits, for its row: the thread's title, or "No thread". */
export function hitPlace(hit: { thread: string | null }): string {
  return hit.thread ?? 'No thread';
}
