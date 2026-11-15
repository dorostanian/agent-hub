// Removing an assistant (node) from the hub, Settings > Chat.

export type HostRef = { name: string; online: boolean };

/** The confirm text: what goes, and how the node comes back. */
export function removeNote(h: HostRef): string {
  const base = 'Deletes its messages, threads, pins, checklists and secrets from the hub and revokes its node token. To rejoin, the node enrolls again and you approve it.';
  return h.online ? `${h.name} is online right now. ${base}` : base;
}

/** An offline host needs one tap on Remove; an online one also needs its name typed. */
export function canRemove(h: HostRef, typed: string): boolean {
  return !h.online || typed.trim() === h.name;
}

/** The host list without the removed one, and which host to show next. */
export function dropHost<T extends { name: string }>(hosts: T[], name: string, current: string | null) {
  const rest = hosts.filter((h) => h.name !== name);
  return { hosts: rest, current: current === name ? (rest[0]?.name ?? null) : current };
}
