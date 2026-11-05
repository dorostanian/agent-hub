import type { View } from './types';

/** The tab a search hit opens: its thread, or the default tab (the Inbox) for one in no thread. */
export function hitView(hit: { thread_id: number | null }): View {
  return hit.thread_id ?? 'all';
}

/** Where a hit sits, for its row: the thread's title, or "No thread". */
export function hitPlace(hit: { thread: string | null }): string {
  return hit.thread ?? 'No thread';
}

/** The palette's two lists: its commands, assistants and threads, or messages found across all assistants. */
export type PaletteScope = 'items' | 'messages';

/** Tab flips the palette between its items and the search of all messages. */
export function nextScope(scope: PaletteScope): PaletteScope {
  return scope === 'items' ? 'messages' : 'items';
}
