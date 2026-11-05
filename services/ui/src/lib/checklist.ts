import type { ChecklistItem, Thread } from './types';

/** A thread's checklist: open items oldest first, done ones latest ticked first. */
export function checklistOf(t: Pick<Thread, 'checklist'> | undefined): { open: ChecklistItem[]; done: ChecklistItem[] } {
  const items = t?.checklist ?? [];
  const open = items.filter((c) => !c.done);
  const done = items.filter((c) => c.done).sort((a, b) => (b.done_at ?? '').localeCompare(a.done_at ?? '') || b.id - a.id);
  return { open, done };
}

/** One short line, as the hub keeps it. */
export const checkText = (text: string) => text.split(/\s+/).filter(Boolean).join(' ');

/** Desktop side panel shown or collapsed, kept per device (shown unless collapsed once). Phones
 * open it as a sheet from the top bar each time. */
const KEY = 'checklist-hidden';

export function loadChecklistShown(): boolean {
  try {
    return localStorage.getItem(KEY) !== '1';
  } catch {
    return true;
  }
}

export function saveChecklistShown(shown: boolean) {
  try {
    if (shown) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, '1');
  } catch {
    /* private mode */
  }
}
