import type { View } from './types';

/** One stop in the back/forward history: an assistant and the tab open in its chat. */
export type Place = { host: string; view: View };
export type Nav = { stack: Place[]; at: number };

export const HISTORY_MAX = 100;
export const emptyNav = (): Nav => ({ stack: [], at: -1 });

const same = (a: Place | undefined, b: Place) => !!a && a.host === b.host && a.view === b.view;

/** Go somewhere, like a browser: the forward entries go; the current place again adds nothing. */
export function visit(nav: Nav, p: Place): Nav {
  if (same(nav.stack[nav.at], p)) return nav;
  const stack = [...nav.stack.slice(0, nav.at + 1), p].slice(-HISTORY_MAX);
  return { stack, at: stack.length - 1 };
}

/** Back (-1) or forward (1), passing over places that are gone (`ok` false); null at either end. */
export function step(nav: Nav, dir: -1 | 1, ok: (p: Place) => boolean = () => true): Nav | null {
  for (let i = nav.at + dir; i >= 0 && i < nav.stack.length; i += dir) {
    if (ok(nav.stack[i])) return { ...nav, at: i };
  }
  return null;
}

/** ⌘/Ctrl + [ = back (-1), ⌘/Ctrl + ] = forward (1), anything else 0. */
export function historyKey(
  e: Pick<KeyboardEvent, 'key' | 'code' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'altKey'>,
): -1 | 0 | 1 {
  if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey) return 0;
  if (e.key === '[' || e.code === 'BracketLeft') return -1;
  if (e.key === ']' || e.code === 'BracketRight') return 1;
  return 0;
}
