/** Desktop sidebar hidden or shown, kept per device in localStorage. Phones keep the drawer. */
const KEY = 'sidebar-hidden';

export function loadSidebarHidden(): boolean {
  try {
    return localStorage.getItem(KEY) === '1';
  } catch {
    return false;
  }
}

export function saveSidebarHidden(hidden: boolean) {
  try {
    if (hidden) localStorage.setItem(KEY, '1');
    else localStorage.removeItem(KEY);
  } catch {
    /* private mode */
  }
}

/** Cmd/Ctrl+B hides or shows the sidebar, also while typing (the composer has no bold). */
export function isSidebarShortcut(e: Pick<KeyboardEvent, 'key' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'altKey'>): boolean {
  return (e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'b';
}

/** What the app shows for an assistant: its display name when renamed, else its name. */
export const hostLabel = (h: { name: string; display_name?: string | null }) => h.display_name || h.name;
