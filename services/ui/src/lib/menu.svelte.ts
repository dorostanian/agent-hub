import { Copy, CornerDownRight, FolderInput, Forward, Hash, Pin, Reply, TextCursor, Trash2, Volume2 } from '@lucide/svelte';
import { applyPrefs, menuActions, type MenuAction, type MenuPref } from './msgmenu';
import type { Msg } from './types';

export const ICONS = { reply: Reply, answer: CornerDownRight, copy: Copy, speak: Volume2, select: TextCursor, forward: Forward, move: FolderInput, pin: Pin, 'copy-id': Hash, delete: Trash2 };

/** Message context menu state, kept apart from the main store. */
export const menu = $state({
  /** open menu: the message, where it was opened, sheet (touch) or popover, and where focus goes back */
  open: null as null | { m: Msg; x: number; y: number; sheet: boolean; from: HTMLElement | null },
  /** message whose bubble is selectable right now ("Select text" on touch) */
  selecting: null as number | null,
  /** "Go to answer": the message and which of its replies it opened last, so the next pick goes on */
  answerAt: null as null | { id: number; i: number },
  /** composer prefill, taken (and cleared) by the composer: "Forward to" */
  draft: null as string | null,
  /** hub-wide action order and on/off, synced over SSE; empty = defaults */
  prefs: [] as MenuPref[],
});

export function openMenu(m: Msg, x: number, y: number, sheet: boolean, from: HTMLElement | null = null) {
  menu.open = { m, x, y, sheet, from };
}

/** Menu items for a message on this device, after the hub-wide prefs. `others` = assistants to forward to,
 * `answers` = assistant replies to it. */
export function itemsFor(m: Msg, others: number, answers = 0): MenuAction[] {
  const touch = matchMedia('(pointer: coarse)').matches;
  return applyPrefs(menuActions(m, { touch, tts: 'speechSynthesis' in window, others, answers }), menu.prefs);
}

export function closeMenu() {
  const from = menu.open?.from;
  menu.open = null;
  from?.focus({ preventScroll: true });
}

export const setMenuPrefs = (v: { items?: MenuPref[] }) => (menu.prefs = v.items ?? []);

const URL_ = '/api/settings/msgmenu';

export function loadMenuPrefs() {
  fetch(URL_)
    .then((r) => (r.ok ? r.json() : null))
    .then((v) => v && setMenuPrefs(v))
    .catch(() => {});
}

export async function saveMenuPrefs(items: MenuPref[]) {
  const r = await fetch(URL_, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items }),
  });
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
  setMenuPrefs(await r.json());
}
