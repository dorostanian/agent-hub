import { bellOpen, bellTarget, type ActionMsg, type BellEntry } from './status.ts';
import type { View } from './types';

/** How long a card answered from the strip stays, showing its answer, before it goes. */
export const ANSWERED_MS = 6000;
/** Up to this many open cards the strip opens by itself; more start as the "N need you" bar. */
export const STICKY_OPEN_MAX = 2;

/** A card's identity across hub updates: an action's message id, a waiting item's host and
 * text (its bell key changes each time the host rewrites its status). */
export const stickyKey = (e: BellEntry<ActionMsg>) => (e.kind === 'action' ? `#${e.msg.id}` : `${e.host}\n${e.item.text}`);

/** The bell's cards that belong to the open tab of a host's chat: All takes every card of the
 * host; a thread takes its action messages and the waiting items whose `ref` is one of its
 * messages (`threadOf` gives a message's thread, undefined when not loaded). */
export function threadNeeds<E extends BellEntry<ActionMsg>>(
  entries: E[],
  host: string,
  view: View,
  threadOf: (id: number) => number | null | undefined,
): E[] {
  return entries.filter((e) => {
    if (e.host !== host) return false;
    if (view === 'all') return true;
    if (e.kind === 'action') return e.msg.thread_id === view;
    const id = bellTarget(e);
    return id !== null && threadOf(id) === view;
  });
}

export type Sticky<E> = { key: string; e: E; answeredAt: number | null };

/** The strip's cards: open ones keep their place across updates (new ones go last, in bell
 * order); a card that stops being open (answered, done, gone) stays `ms` with its answer shown,
 * from the time it was first seen closed. Cards that were never open here are left out. */
export function stickyCards<E extends BellEntry<ActionMsg>>(prev: Sticky<E>[], cards: E[], now: number, ms = ANSWERED_MS): Sticky<E>[] {
  const byKey = new Map(cards.map((e) => [stickyKey(e), e]));
  const out: Sticky<E>[] = [];
  const seen = new Set<string>();
  for (const p of prev) {
    const e = byKey.get(p.key);
    seen.add(p.key);
    if (e && bellOpen(e)) out.push({ key: p.key, e, answeredAt: null });
    else {
      const at = p.answeredAt ?? now;
      if (now - at < ms) out.push({ key: p.key, e: e ?? p.e, answeredAt: at });
    }
  }
  for (const [key, e] of byKey) if (!seen.has(key) && bellOpen(e)) out.push({ key, e, answeredAt: null });
  return out;
}

/** Open when the user toggled it open, else while few cards are open. */
export const stickyExpanded = (open: number, toggled: boolean | null) => toggled ?? open <= STICKY_OPEN_MAX;

/** "1 needs you", "3 need you" */
export const needLabel = (n: number) => `${n} ${n === 1 ? 'needs' : 'need'} you`;

/** Where an Escape keypress came from, for the strip: no text field, the composer while empty
 * and without a quoted reply, or any other field (or a composer with text or a quote). */
export type EscFrom = 'none' | 'composer' | 'field';

/** Escape collapses the open strip unless something else takes it: a panel, dialog or menu
 * above the chat (`overlay`), a text field that keeps its own Escape, or a handler that
 * swallowed it (`prevented`, e.g. the voice recorder cancelling). */
export const escCollapses = (expanded: boolean, overlay: boolean, from: EscFrom, prevented = false) =>
  expanded && !overlay && from !== 'field' && !prevented;
