export type WaitingItem = { text: string; buttons: string[]; answer: string | null };

/** How a "Waiting on you" button looks: the chosen one, dimmed others once answered, or a
 * tap in flight (`pending`, the label being sent) that locks the item until the hub confirms. */
export function buttonState(item: WaitingItem, label: string, pending: string | null): 'chosen' | 'dim' | 'idle' {
  const picked = item.answer ?? pending;
  if (!picked) return 'idle';
  return picked === label ? 'chosen' : 'dim';
}
