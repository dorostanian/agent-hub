export type WaitingItem = { text: string; buttons: string[]; answer: string | null; reply?: string | null };

/** How a "Waiting on you" button looks: the chosen one, dimmed others once answered, or a
 * tap in flight (`pending`, the label being sent) that locks the item until the hub confirms.
 * A typed reply (sent or in flight) dims all buttons. */
export function buttonState(
  item: WaitingItem,
  label: string,
  pending: string | null,
  replying = false,
): 'chosen' | 'dim' | 'idle' {
  if (item.reply || replying) return 'dim';
  const picked = item.answer ?? pending;
  if (!picked) return 'idle';
  return picked === label ? 'chosen' : 'dim';
}

/** The reply box shows only while the item is still open. */
export const canReply = (item: WaitingItem, pending: string | null, replying: boolean) =>
  !item.answer && !item.reply && !pending && !replying;
