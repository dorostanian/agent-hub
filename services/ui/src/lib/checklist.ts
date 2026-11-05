import type { ChecklistItem, ChecklistStatus, Thread } from './types';

export type Checklist = { open: ChecklistItem[]; working: ChecklistItem[]; dismissed: ChecklistItem[] };

const statusOf = (c: ChecklistItem): ChecklistStatus => c.status ?? (c.done ? 'done' : 'open');

/** A thread's checklist as the panel shows it: open and in progress items oldest first,
 * dismissed ones latest added first. Done items (ticked by the assistant) are left out. */
export function checklistOf(t: Pick<Thread, 'checklist'> | undefined): Checklist {
  const items = t?.checklist ?? [];
  const of = (s: ChecklistStatus) => items.filter((c) => statusOf(c) === s);
  return { open: of('open'), working: of('working'), dismissed: of('dismissed').sort((a, b) => b.id - a.id) };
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
