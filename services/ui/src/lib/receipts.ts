// Read receipts on the user's own messages, and the compact "✓ chosen" line that replaces
// buttons, lists and forms once they are answered.

type ReceiptMsg = {
  id: number;
  direction: 'in' | 'out';
  kind: string;
  reactions: string[];
  created_at?: string;
  delivered_at?: string | null;
  seen_at?: string | null;
  pending?: boolean;
  failed?: boolean;
};

export type Receipt = 'queued' | 'delivered' | 'seen' | 'working' | 'answered';

export const RECEIPTS: Record<Receipt, { icon: string; label: string }> = {
  queued: { icon: '🕓', label: "Waiting: not in the assistant's session yet" },
  delivered: { icon: '✓', label: 'Delivered to the assistant' },
  seen: { icon: '👀', label: 'Seen: the assistant took it' },
  working: { icon: '👨‍💻', label: 'Working on it' },
  answered: { icon: '👌', label: 'Answered' },
};

// the assistant's own acks ("hub-react <id> 👀 / 👨‍💻") are shown as the receipt instead
const RECEIPT_REACTIONS = ['👀', '👨‍💻'];

const mine = (m: ReceiptMsg) => m.direction === 'in' && m.kind !== 'peer';

// a message not typed into the session yet (node offline, session down) waits with a clock;
// older ones without receipts (sent before receipts existed) are not waiting
const QUEUED_FOR = 24 * 3600_000;

/** Furthest step a user's message reached; null for others' messages and while sending. */
export function receipt(m: ReceiptMsg, answered: boolean, now = Date.now()): Receipt | null {
  if (!mine(m) || m.id <= 0 || m.pending || m.failed) return null;
  if (answered) return 'answered';
  if (m.reactions.includes('👨‍💻')) return 'working';
  if (m.seen_at || m.reactions.includes('👀')) return 'seen';
  if (m.delivered_at) return 'delivered';
  if (m.created_at && now - new Date(m.created_at).getTime() < QUEUED_FOR) return 'queued';
  return null;
}

/** Reactions to show next to the receipt (the receipt already covers 👀 and 👨‍💻). */
export const shownReactions = (m: ReceiptMsg) =>
  mine(m) ? m.reactions.filter((r) => !RECEIPT_REACTIONS.includes(r)) : m.reactions;

// the node's own alert when it could not confirm a message (node/main.py deliver) is no answer
const UNCONFIRMED = /^⚠️ #[wp]\d+ may not have reached the assistant$/;

type ReplyMsg = { direction: string; kind: string; reply_to: number | null; text?: string };
// hub notices (the busy receipt, a worker's progress line, the pickup watchdog) are no answer
export const isAnswer = (m: ReplyMsg) =>
  m.direction === 'out' && m.kind !== 'peer' && m.kind !== 'notice' && !!m.reply_to && !UNCONFIRMED.test(m.text ?? '');

/** Ids of user messages the assistant replied to. */
export function answeredIds(list: ReplyMsg[]) {
  return new Set(list.filter(isAnswer).map((m) => m.reply_to!));
}

/** The assistant's replies to message `id` in `list`, oldest first, with their thread ("Go to answer"). */
export function answersTo(list: (ReplyMsg & { id: number; thread_id?: number | null })[], id: number) {
  return list.filter((m) => m.reply_to === id && isAnswer(m)).map((m) => ({ id: m.id, thread_id: m.thread_id ?? null }));
}

const show = (v: unknown) => (Array.isArray(v) ? v.join(', ') : typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v ?? ''));

/** What the user chose, for the line that replaces the buttons, list or form. */
export function answerText(
  answer: { type: string; value: unknown } | null | undefined,
  fields: { name: string; label?: string }[] = [],
): string {
  if (!answer) return '';
  const v = answer.value;
  if (answer.type === 'form' && v && typeof v === 'object' && !Array.isArray(v)) {
    const vals = v as Record<string, unknown>;
    const names = fields.length ? fields.map((f) => f.name) : Object.keys(vals);
    return names
      .filter((n) => show(vals[n]) !== '')
      .map((n) => `${fields.find((f) => f.name === n)?.label ?? n}: ${show(vals[n])}`)
      .join(' · ');
  }
  return show(v);
}
