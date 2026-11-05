<script lang="ts">
  import { onMount } from 'svelte';
  import { blocksScroll, lockDirection, settleOpen, startsAtEdge, visibleWidth } from '../lib/drawer';
  import { store } from '../lib/store.svelte';
  import Sidebar from './Sidebar.svelte';

  // Mobile sidebar drawer: hamburger, edge swipe to open, swipe left to close; follows the finger.
  let width = $state(300);
  let visible = $state<number | null>(null); // px shown while dragging, null when not dragging

  onMount(() => {
    let mode: 'open' | 'close' | null = null;
    let lock: 'h' | 'v' | null = null;
    let x0 = 0;
    let y0 = 0;
    let lastX = 0;
    let lastT = 0;
    let velocity = 0;

    const start = (e: TouchEvent) => {
      if (e.touches.length !== 1 || store.palette || store.settings || store.agent || store.needs || store.checklistSheet) return;
      const t = e.touches[0];
      mode = store.sidebar ? 'close' : startsAtEdge(t.clientX, innerWidth) ? 'open' : null;
      if (!mode) return;
      lock = null;
      x0 = lastX = t.clientX;
      y0 = t.clientY;
      lastT = e.timeStamp;
      velocity = 0;
    };
    const move = (e: TouchEvent) => {
      if (!mode || lock === 'v') return;
      const t = e.touches[0];
      const dx = t.clientX - x0;
      if (!lock) {
        lock = lockDirection(dx, t.clientY - y0);
        if (lock !== 'h') return;
      }
      if (blocksScroll(mode, lock) && e.cancelable) e.preventDefault(); // drawer moves, chat stays
      const dt = e.timeStamp - lastT;
      if (dt > 0) velocity = (t.clientX - lastX) / dt;
      lastX = t.clientX;
      lastT = e.timeStamp;
      visible = visibleWidth(mode, dx, width);
    };
    const end = () => {
      if (mode && lock === 'h' && visible !== null) store.sidebar = settleOpen(mode, visible, width, velocity);
      mode = null;
      lock = null;
      visible = null;
    };
    const opts = { passive: true };
    addEventListener('touchstart', start, opts);
    addEventListener('touchmove', move, { passive: false });
    addEventListener('touchend', end, opts);
    addEventListener('touchcancel', end, opts);
    return () => {
      removeEventListener('touchstart', start);
      removeEventListener('touchmove', move);
      removeEventListener('touchend', end);
      removeEventListener('touchcancel', end);
    };
  });

  const shown = $derived(visible ?? (store.sidebar ? width : 0));
  const dragging = $derived(visible !== null);
</script>

<div class="md:hidden">
  <div
    class="fixed inset-0 z-40 bg-black/25 {dragging ? '' : 'transition-opacity duration-200'} {shown > 0 ? '' : 'pointer-events-none'}"
    style="opacity: {width ? shown / width : 0}"
    role="presentation"
    onclick={() => (store.sidebar = false)}
  ></div>
  <div
    bind:clientWidth={width}
    class="fixed inset-y-0 left-0 z-50 w-[78%] max-w-xs {shown > 0 ? 'shadow-2xl' : 'pointer-events-none'} {dragging ? '' : 'transition-transform duration-200 ease-out'}"
    style="transform: translateX({shown - width}px)"
    aria-hidden={shown === 0}
  >
    <Sidebar />
  </div>
</div>
