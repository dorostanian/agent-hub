/** In-app toast for a live message: only assistant replies from a host other than the one open.
 * Assistant-to-assistant (kind "peer") traffic never toasts, nor does a host muted on this device. */
export function shouldToast(o: { direction: 'in' | 'out'; kind?: string; host: string; current: string | null; fresh: boolean; visible: boolean; muted?: boolean }) {
  return o.fresh && o.visible && !o.muted && o.direction === 'out' && o.kind !== 'peer' && o.host !== o.current;
}

/** Muted host list after toggling one host (sorted, no duplicates). */
export function withMute(list: string[], host: string, muted: boolean): string[] {
  const rest = list.filter((h) => h !== host);
  return (muted ? [...rest, host] : rest).sort();
}
