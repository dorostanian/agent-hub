/** Unsent composer text, one draft per assistant, kept per device in localStorage. */
const key = (host: string) => `draft:${host}`;

export function loadDraft(host: string): string {
  try {
    return localStorage.getItem(key(host)) ?? '';
  } catch {
    return '';
  }
}

/** Empty text drops the draft. */
export function saveDraft(host: string, text: string) {
  try {
    if (text) localStorage.setItem(key(host), text);
    else localStorage.removeItem(key(host));
  } catch {
    /* private mode */
  }
}
