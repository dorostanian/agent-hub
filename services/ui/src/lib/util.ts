import { startsAtEdge } from './drawer.ts';
import { linkify, parseRef, type RefOpts } from './links.ts';
import { htmlText, moved } from './msgmenu.ts';

export const ts = (iso: string | null) => (iso ? new Date(iso).getTime() : 0);

export function elapsed(from: string | null, now: number): string {
  if (!from) return '';
  const s = Math.max(0, Math.floor((now - ts(from)) / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, '0')}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`;
}

/** Size for file chips: "820 B", "14 KB", "2.4 MB". */
export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  const mb = kb / 1024;
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

export function clock(iso: string): string {
  const d = new Date(iso);
  const same = new Date().toDateString() === d.toDateString();
  return same
    ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

/** Relative time for action messages: "just now", "5 min ago", "2 hours ago", "3 days ago",
 * then a short date ("3 Nov", "3 Nov 2025" in another year) from 7 days on. */
export function relTime(iso: string, now: number): string {
  const d = new Date(iso);
  const s = Math.max(0, Math.floor((now - d.getTime()) / 1000));
  const n = (v: number, unit: string) => `${v} ${unit}${v === 1 ? '' : 's'} ago`;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return n(Math.floor(s / 3600), 'hour');
  if (s < 7 * 86400) return n(Math.floor(s / 86400), 'day');
  const year = d.getFullYear() !== new Date(now).getFullYear();
  return d.toLocaleDateString(['en-GB'], { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}) });
}

/** Compact age for thread tabs: "now", "5m", "2h", "3d", then a short date ("3 Nov", "3 Nov 2025"
 * in another year) from 7 days on. */
export function ago(iso: string, now: number): string {
  const d = new Date(iso);
  const s = Math.max(0, Math.floor((now - d.getTime()) / 1000));
  if (s < 60) return 'now';
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)}d`;
  const year = d.getFullYear() !== new Date(now).getFullYear();
  return d.toLocaleDateString(['en-GB'], { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}) });
}

/** Short time of the last activity: "14:32" today, "Tue 14:32" within the week, then "24 Nov"
 * ("24 Nov 2025" in another year). */
export function stamp(iso: string, now: number): string {
  if (!iso) return '';
  const d = new Date(iso);
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  const day = new Date(now);
  if (d.toDateString() === day.toDateString()) return hm;
  day.setHours(0, 0, 0, 0);
  if (d.getTime() >= day.getTime() - 6 * 86400000) return `${d.toLocaleDateString(['en-GB'], { weekday: 'short' })} ${hm}`;
  const year = d.getFullYear() !== day.getFullYear();
  return d.toLocaleDateString(['en-GB'], { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}) });
}

/** Text of message HTML for previews and copy; block edges become line breaks, unlike textContent. */
export function plain(html: string): string {
  return htmlText(html);
}

export async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false; /* clipboard needs https or localhost */
  }
}

/** Svelte action: copy buttons on <pre>, click-to-copy on inline <code>, bare links (and with
 * `refs`, #w/#p/t refs) clickable. */
export function enhance(node: HTMLElement, refs?: RefOpts) {
  const decorate = () => {
    node.querySelectorAll('pre').forEach((pre) => {
      if (pre.querySelector('.copy-btn')) return;
      const b = document.createElement('button');
      b.className = 'copy-btn';
      b.textContent = 'copy';
      b.onclick = (e) => {
        e.stopPropagation();
        copy(pre.innerText.replace(/copy$/, '').trimEnd());
        b.textContent = 'copied';
        setTimeout(() => (b.textContent = 'copy'), 1200);
      };
      pre.appendChild(b);
    });
    linkify(node, refs);
  };
  const onClick = (e: MouseEvent) => {
    const t = e.target as HTMLElement;
    const ref = t.closest<HTMLElement>('a[data-ref]');
    if (ref && refs) {
      e.preventDefault();
      refs.open(parseRef(ref.dataset.ref!));
      return;
    }
    if (t.tagName === 'CODE' && t.parentElement?.tagName !== 'PRE') copy(t.innerText);
  };
  decorate();
  const obs = new MutationObserver(decorate);
  obs.observe(node, { childList: true, subtree: true });
  node.addEventListener('click', onClick);
  return {
    update(next?: RefOpts) {
      const changed = next?.threads.join() !== refs?.threads.join();
      refs = next;
      if (changed) decorate(); // a thread that now exists links its refs
    },
    destroy() {
      obs.disconnect();
      node.removeEventListener('click', onClick);
    },
  };
}

/** Swallow the click that ends a long-press, so it cannot also tap whatever is under the finger. */
function swallowClick() {
  const stop = (e: Event) => {
    e.preventDefault();
    e.stopPropagation();
  };
  window.addEventListener('click', stop, { capture: true, once: true });
  setTimeout(() => window.removeEventListener('click', stop, { capture: true }), 400);
}

/** Svelte action: call `fn` after a 450 ms touch hold that stays put (a scroll or swipe cancels it). */
export function longpress(node: HTMLElement, fn: ((e: PointerEvent) => void) | null) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let x0 = 0;
  let y0 = 0;
  let fired = false;
  const start = (e: PointerEvent) => {
    if (e.pointerType !== 'touch' || !fn) return;
    x0 = e.clientX;
    y0 = e.clientY;
    fired = false;
    clearTimeout(timer);
    timer = setTimeout(() => {
      fired = true;
      navigator.vibrate?.(10);
      fn?.(e);
    }, 450);
  };
  const cancel = () => clearTimeout(timer);
  const move = (e: PointerEvent) => moved(e.clientX - x0, e.clientY - y0) && cancel();
  const up = () => {
    cancel();
    if (fired) swallowClick();
    fired = false;
  };
  node.addEventListener('pointerdown', start);
  node.addEventListener('pointerup', up);
  node.addEventListener('pointermove', move);
  node.addEventListener('pointercancel', cancel);
  return {
    update(next: ((e: PointerEvent) => void) | null) {
      fn = next;
    },
    destroy() {
      cancel();
      node.removeEventListener('pointerdown', start);
      node.removeEventListener('pointerup', up);
      node.removeEventListener('pointermove', move);
      node.removeEventListener('pointercancel', cancel);
    },
  };
}

/** Rubber-band offset for a right swipe: follows the finger, then resists past `max`. */
export function swipeOffset(dx: number, max = 90): number {
  if (dx <= 0) return 0;
  return dx <= max ? dx : max + (dx - max) * 0.25;
}

/** Svelte action: swipe right on touch. Calls `move(dx)` while dragging and `end(dx)` on release.
 * Locks to horizontal only after a clearly horizontal move, so vertical scroll keeps working. */
export function swipe(node: HTMLElement, opts: { move: (dx: number) => void; end: (dx: number) => void }) {
  let x0 = 0;
  let y0 = 0;
  let mode: 'idle' | 'pending' | 'h' | 'v' = 'idle';
  node.style.touchAction = 'pan-y';
  const start = (e: TouchEvent) => {
    if (e.touches.length !== 1 || startsAtEdge(e.touches[0].clientX, innerWidth)) return; // edge = open drawer
    x0 = e.touches[0].clientX;
    y0 = e.touches[0].clientY;
    mode = 'pending';
  };
  const move = (e: TouchEvent) => {
    if (mode === 'idle' || mode === 'v') return;
    const dx = e.touches[0].clientX - x0;
    const dy = e.touches[0].clientY - y0;
    if (mode === 'pending') {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      mode = dx > 0 && Math.abs(dx) > Math.abs(dy) * 1.5 ? 'h' : 'v';
      if (mode === 'v') return;
    }
    opts.move(swipeOffset(dx));
  };
  const end = (e: TouchEvent) => {
    if (mode === 'h') opts.end(swipeOffset((e.changedTouches[0]?.clientX ?? x0) - x0));
    mode = 'idle';
  };
  const cancel = () => {
    if (mode === 'h') opts.end(0);
    mode = 'idle';
  };
  node.addEventListener('touchstart', start, { passive: true });
  node.addEventListener('touchmove', move, { passive: true });
  node.addEventListener('touchend', end);
  node.addEventListener('touchcancel', cancel);
  return {
    update(next: typeof opts) {
      opts = next;
    },
    destroy() {
      node.removeEventListener('touchstart', start);
      node.removeEventListener('touchmove', move);
      node.removeEventListener('touchend', end);
      node.removeEventListener('touchcancel', cancel);
    },
  };
}

/** Show the "to the last message" button once the list is scrolled this far up from the bottom. */
export const JUMP_PX = 240;
export const awayFromBottom = (scrollHeight: number, scrollTop: number, clientHeight: number, px = JUMP_PX) =>
  scrollHeight - scrollTop - clientHeight > px;
