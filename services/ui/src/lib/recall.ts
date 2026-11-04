import type { Msg } from './types';

/** The user's own typed messages in the open tab (`msgs` oldest first), newest first, each text once. */
export function sentTexts(msgs: Pick<Msg, 'direction' | 'kind' | 'text'>[]): string[] {
  const out: string[] = [];
  for (let i = msgs.length - 1; i >= 0; i--) {
    const m = msgs[i];
    if (m.direction !== 'in' || m.kind !== 'text' || !m.text.trim() || out.includes(m.text)) continue;
    out.push(m.text);
  }
  return out;
}

export type RecallBox = { at: number; texts: string[]; text: string; start: number; end: number };

/**
 * ArrowUp / ArrowDown in the composer: the sent message to show next (index into `texts`,
 * -1 = back to the empty box), or null to leave the key alone. Up starts from an empty box;
 * while an entry shows unchanged, Up goes older with the caret on its first line and Down
 * newer with the caret on its last line. An edited entry is a normal draft again.
 */
export function recallKey(
  e: Pick<KeyboardEvent, 'key' | 'shiftKey' | 'altKey' | 'metaKey' | 'ctrlKey' | 'isComposing'>,
  b: RecallBox,
): number | null {
  if (e.shiftKey || e.altKey || e.metaKey || e.ctrlKey || e.isComposing || b.start !== b.end) return null;
  const browsing = b.at >= 0 && b.texts[b.at] === b.text;
  if (!browsing && b.text !== '') return null;
  const at = browsing ? b.at : -1;
  if (e.key === 'ArrowUp') {
    if (b.text.slice(0, b.start).includes('\n')) return null;
    return at + 1 < b.texts.length ? at + 1 : null;
  }
  if (e.key === 'ArrowDown') {
    if (!browsing || b.text.slice(b.end).includes('\n')) return null;
    return at - 1;
  }
  return null;
}
