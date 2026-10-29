/** In-app toast for a live message: only assistant replies from a host other than the one open. */
export function shouldToast(o: { direction: 'in' | 'out'; host: string; current: string | null; fresh: boolean; visible: boolean }) {
  return o.fresh && o.visible && o.direction === 'out' && o.host !== o.current;
}
