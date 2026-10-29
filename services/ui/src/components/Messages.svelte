<script lang="ts">
  import { tick } from 'svelte';
  import { answeredIds } from '../lib/receipts';
  import { repliedIds } from '../lib/status';
  import { loadMessages, store } from '../lib/store.svelte';
  import Bubble from './Bubble.svelte';
  import StatusCard from './StatusCard.svelte';

  const list = $derived(store.current ? (store.messages[store.current] ?? []) : []);
  const byId = $derived(new Map(list.map((m) => [m.id, m])));
  const answered = $derived(answeredIds(list));
  const replied = $derived(repliedIds(list));
  let el: HTMLDivElement | undefined = $state();
  let stick = true;
  let lastHost: string | null = null;

  function onScroll() {
    if (el) stick = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  }

  $effect(() => {
    void list.length;
    void list[list.length - 1]?.id;
    const switched = lastHost !== store.current;
    lastHost = store.current;
    if (switched) stick = true;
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

<div bind:this={el} onscroll={onScroll} class="scroll-thin flex-1 touch-pan-y overflow-x-hidden overflow-y-auto overscroll-x-none">
  <StatusCard />
  <div class="mx-auto w-full max-w-3xl space-y-2.5 px-3 py-4 md:px-6">
    {#if store.current && store.hasMore[store.current]}
      <div class="text-center">
        <button class="rounded-full border border-line px-3 py-1 text-[11px] text-mute hover:text-ink" onclick={older}>Load older</button>
      </div>
    {/if}
    {#each list as m (m.id)}
      <Bubble {m} quoted={m.reply_to ? byId.get(m.reply_to) : undefined} answered={answered.has(m.id)} replied={replied.has(m.id)} />
    {:else}
      <p class="pt-16 text-center text-[12px] text-mute">No messages yet. Say hi, or press / for commands.</p>
    {/each}
  </div>
</div>
