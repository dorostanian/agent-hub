<script lang="ts">
  import { Hand } from '@lucide/svelte';
  import { arrived, bell, bellKeys } from '../lib/status';
  import { store } from '../lib/store.svelte';

  // open waiting items and action messages on every host: the popup lists them all, each card
  // names its host
  const keys = $derived(bellKeys(bell(store.hosts, store.now)));
  const count = $derived(keys.length);
  let btn: HTMLButtonElement | undefined = $state();

  // brief pulse when a new item opens (not on first load)
  let pulse = $state(false);
  let seen: Set<string> | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    const next = keys;
    if (!store.hosts.length) return;
    if (arrived(seen, next)) {
      pulse = true;
      clearTimeout(timer);
      timer = setTimeout(() => (pulse = false), 2600);
    }
    seen = new Set(next);
  });

  function toggle() {
    if (store.needs || !btn) {
      store.needs = null;
      return;
    }
    const r = btn.getBoundingClientRect();
    store.needs = { top: Math.round(r.bottom + 6), right: Math.max(8, Math.round(innerWidth - r.right)) };
  }
</script>

<!-- soft red like the Interrupt button while something is open, muted at 0 -->
<button
  bind:this={btn}
  class="relative mr-0.5 rounded-lg p-1.5 transition-colors
    {count ? 'text-danger hover:bg-danger/20' : 'text-mute/45 hover:bg-line/50'}
    {store.needs ? (count ? 'bg-danger/12' : 'bg-line/50') : ''}"
  onclick={toggle}
  title={count ? `${count} item${count > 1 ? 's' : ''} need${count > 1 ? '' : 's'} you` : 'Nothing needs you'}
  aria-label={count ? `Needs you: ${count} open` : 'Needs you: nothing open'}
  aria-expanded={!!store.needs}
>
  <Hand size={15} strokeWidth={1.75} />
  {#if count}
    <span class="pointer-events-none absolute -top-0.5 -right-0.5 flex">
      {#if pulse}<span class="absolute inset-0 rounded-full bg-danger/70 motion-safe:animate-ping"></span>{/if}
      <span
        class="relative min-w-[15px] rounded-full bg-danger px-1 text-center text-[9.5px] leading-[15px] font-semibold text-panel tabular-nums
          ring-2 ring-panel transition-transform {pulse ? 'motion-safe:scale-110' : ''}"
      >{count > 9 ? '9+' : count}</span>
    </span>
  {/if}
</button>
