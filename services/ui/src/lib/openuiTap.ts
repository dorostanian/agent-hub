/** Taps on OpenUI cards and Buttons: the action text a tap sends (as the hub checks it) and how
 * a tappable part looks for a message's answer. */
export const TAP_MAX = 200;

/** Whitespace collapsed, cut at TAP_MAX; '' when there is nothing to send. */
export function tapText(v: unknown): string {
  return typeof v === 'string' ? v.split(/\s+/).filter(Boolean).join(' ').slice(0, TAP_MAX) : '';
}

/** `chosen`: null while the message is unanswered, else the action sent ('' for an answer of
 * another kind). */
export function tapState(chosen: string | null, action: string): 'open' | 'chosen' | 'dim' {
  if (chosen === null) return 'open';
  return chosen === tapText(action) ? 'chosen' : 'dim';
}

/** What a message's answer means for its OpenUI taps. */
export function chosenOf(answer: { type: string; value: unknown } | null | undefined): string | null {
  if (!answer) return null;
  return answer.type === 'openui' ? tapText(answer.value) : '';
}
