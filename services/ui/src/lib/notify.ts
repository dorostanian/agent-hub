/** In-app toast for a live message: only assistant replies from a host other than the one open.
 * Assistant-to-assistant (kind "peer") traffic never toasts. */
export function shouldToast(o: { direction: 'in' | 'out'; kind?: string; host: string; current: string | null; fresh: boolean; visible: boolean }) {
  return o.fresh && o.visible && o.direction === 'out' && o.kind !== 'peer' && o.host !== o.current;
}
