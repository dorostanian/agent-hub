<script lang="ts">
  import { ArrowDown } from '@lucide/svelte';
  import { tick } from 'svelte';
  import { fade } from 'svelte/transition';
  import { answeredIds } from '../lib/receipts';
  import { repliedIds } from '../lib/status';
  import { awayFromBottom } from '../lib/util';
  import { loadMessages, store, threadTitle, viewOf } from '../lib/store.svelte';
  import Bubble from './Bubble.svelte';
  import Spinner from './Spinner.svelte';
  import StatusCard from './StatusCard.svelte';
  import { sameWorker } from '../lib/worker';

  const list = $derived(store.current ? (store.messages[store.current] ?? []) : []);
  const byId = $derived(new Map(list.map((m) => [m.id, m])));
  const answered = $derived(answeredIds(list));
  const replied = $derived(repliedIds(list));
  let el: HTMLDivElement | undefined = $state();
  const view = $derived(store.current ? viewOf(store.current) : 'all');
  let stick = true;
  let lastTab: string | null = null;
  // scrolled up away from the last message: show the button that goes back down
  let away = $state(false);

  function onScroll() {
    if (!el) return;
    stick = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    away = awayFromBottom(el.scrollHeight, el.scrollTop, el.clientHeight);
  }

  function toBottom() {
    if (!el) return;
    stick = true;
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }

  $effect(() => {
    void list.length;
    void list[list.length - 1]?.id;
    // another host or tab: start at the bottom
    const tab = `${store.current}|${view}`;
    const switched = lastTab !== tab;
    lastTab = tab;
    if (switched) [stick, away] = [true, false];
    if (stick) tick().then(() => el && (el.scrollTop = el.scrollHeight));
  });

  async function older() {
    if (!el || !store.current) return;
    const h = el.scrollHeight;
    await loadMessages(store.current, true);
    await tick();
    el.scrollTop = el.scrollHeight - h;
  }
</script>

<div class="relative flex min-h-0 flex-1 flex-col">
  <div bind:this={el} onscroll={onScroll} class="scroll-thin min-h-0 flex-1 touch-pan-y overflow-x-hidden overflow-y-auto overscroll-x-none">
    <StatusCard />
    <div class="mx-auto w-full max-w-3xl space-y-2.5 px-3 py-4 md:px-6">
      {#if store.current && store.older[store.current]}
        <div class="flex h-[26px] items-center justify-center"><Spinner size={16} /></div>
      {:else if store.current && store.hasMore[store.current]}
        <div class="text-center">
          <button class="rounded-full border border-line px-3 py-1 text-[11px] text-mute hover:text-ink" onclick={older}>Load older</button>
        </div>
      {/if}
      {#each list as m, i (m.id)}
        <Bubble {m} cont={sameWorker(list[i - 1], m)} quoted={m.reply_to ? byId.get(m.reply_to) : undefined} answered={answered.has(m.id)} replied={replied.has(m.id)} />
      {:else}
        {#if store.current && store.loading[store.current]}
          <div class="flex justify-center pt-16"><Spinner /></div>
        {:else if store.current}
          <p class="pt-16 text-center text-[12px] text-mute">
            {#if typeof view === 'number'}
              No messages in {threadTitle(store.current, view) ?? 'this thread'} yet. What you send here lands in this thread.
            {:else}
              No messages yet. Say hi, or press / for commands.
            {/if}
          </p>
        {/if}
      {/each}
    </div>
  </div>
  {#if away}
    <button
      transition:fade={{ duration: 120 }}
      class="absolute right-3 bottom-3 z-10 flex size-9 items-center justify-center rounded-full border border-line bg-raised/90 text-mute shadow-md backdrop-blur-sm hover:text-ink md:right-5 md:size-8"
      title="Go to the last message"
      aria-label="Go to the last message"
      data-to-bottom
      onclick={toBottom}
    ><ArrowDown size={15} strokeWidth={1.75} /></button>
  {/if}
</div>
