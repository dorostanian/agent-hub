/** "Read aloud": Gemini speech from the hub, the browser's own voice as fallback. DOM-free core. */

export type Voice = { name: string; style: string };
export type TtsSettings = { voice: string; voices: Voice[]; configured: boolean; model: string };
export type SecretItem = { env: string; ref: string; set: boolean };
export type SecretsStatus = { vault: string; item: string; synced_at: string | null; items: SecretItem[] };

const NAMED: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
const EMOJI = /[\u{1F000}-\u{1FAFF}\u{1FC00}-\u{1FFFF}←-⇿⌀-⏿①-⓿■-➿⤀-⥿⬀-⯿︎️‍⃣]/gu;
const URL_RE = /\b(?:https?:\/\/|www\.)\S+/gi;

function decode(s: string): string {
  return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (all, e: string) => {
    if (e[0] !== '#') return NAMED[e.toLowerCase()] ?? all;
    const code = e[1] === 'x' || e[1] === 'X' ? parseInt(e.slice(2), 16) : Number(e.slice(1));
    return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : all;
  });
}

/** Speakable text of message HTML, like the hub builds it: no quotes, code, link targets, emoji or tags. */
export function naturalText(html: string, limit = 3000): string {
  let t = html.replace(/<br\s*\/?>/gi, '\n').replace(/<(blockquote|pre|code)\b[^>]*>[\s\S]*?<\/\1>/gi, ' ');
  t = t.replace(/<a\b[^>]*>([\s\S]*?)<\/a>/gi, (_, inner: string) => {
    const label = decode(inner.replace(/<[^>]+>/g, '')).trim();
    return !label || /^(?:https?:\/\/|www\.)\S+$/i.test(label) ? '' : label;
  });
  t = decode(t.replace(/<[^>]+>/g, '')).replace(URL_RE, '').replace(EMOJI, '');
  const lines = t
    .replace(/•/g, '\n')
    .split('\n')
    .map((l) => l.replace(/\s+/g, ' ').replace(/^[\s\-*_|·]+|[\s\-*_|·]+$/g, ''))
    .filter(Boolean)
    .map((l) => (/[.!?:;,]$/.test(l) ? l : `${l}.`));
  return lines.join(' ').slice(0, limit).trim();
}

export type ReadDeps = {
  /** POST /api/messages/{id}/speech */
  fetchSpeech: (id: number) => Promise<Pick<Response, 'ok' | 'status' | 'blob'>>;
  /** start playing the audio; rejects when the browser refuses */
  play: (blob: Blob) => Promise<void>;
  /** the browser's own speech */
  fallback: (text: string) => void;
  aborted?: () => boolean;
};

/** Gemini first; the browser voice when the hub has no key (409), Gemini fails or playback is refused. */
export async function readAloud(id: number, html: string, text: string, deps: ReadDeps): Promise<'gemini' | 'browser' | 'aborted' | 'none'> {
  if (id > 0) {
    try {
      const r = await deps.fetchSpeech(id);
      if (deps.aborted?.()) return 'aborted';
      if (r.ok) {
        await deps.play(await r.blob());
        return deps.aborted?.() ? 'aborted' : 'gemini';
      }
      if (r.status === 422) return 'none'; // nothing speakable (only emoji, code or links)
    } catch {
      if (deps.aborted?.()) return 'aborted';
    }
  }
  const said = naturalText(html) || text.trim();
  if (!said) return 'none';
  deps.fallback(said);
  return 'browser';
}
