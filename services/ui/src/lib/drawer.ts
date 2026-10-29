/** Edge-swipe drawer gesture decisions (pure, unit tested). */

export const EDGE = 24; // px from the left edge where an open swipe may start
export const LOCK = 10; // px of movement before deciding the direction
export const OPEN_FRACTION = 0.35;
export const FLING = 0.5; // px/ms

export type Lock = 'h' | 'v' | null;

/** Direction lock: horizontal only when clearly more sideways than vertical. */
export function lockDirection(dx: number, dy: number): Lock {
  if (Math.abs(dx) < LOCK && Math.abs(dy) < LOCK) return null;
  return Math.abs(dx) > Math.abs(dy) * 1.2 ? 'h' : 'v';
}

/** While the drawer follows a horizontal drag, the page must not scroll or pan with it. */
export function blocksScroll(mode: 'open' | 'close' | null, lock: Lock): boolean {
  return mode !== null && lock === 'h';
}

export function startsAtEdge(x: number, viewport: number, edge = EDGE): boolean {
  return viewport < 768 && x <= edge;
}

/** Visible drawer width (0..width) while dragging. */
export function visibleWidth(mode: 'open' | 'close', dx: number, width: number): number {
  const v = mode === 'open' ? dx : width + dx;
  return Math.max(0, Math.min(width, v));
}

/** On release: should the drawer end up open? A fast fling wins, otherwise the distance. */
export function settleOpen(mode: 'open' | 'close', visible: number, width: number, velocity: number): boolean {
  if (Math.abs(velocity) >= FLING) return velocity > 0;
  return mode === 'open' ? visible >= width * OPEN_FRACTION : visible > width * (1 - OPEN_FRACTION);
}
