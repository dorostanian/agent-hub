<script lang="ts">
  import { ArrowDown, Bot, PanelLeftOpen } from '@lucide/svelte';
  import { tick } from 'svelte';
  import { fade, fly } from 'svelte/transition';
  import { answeredIds } from '../lib/receipts';
  import { repliedIds } from '../lib/status';
  import { awayFromBottom } from '../lib/util';
  import { filterOf, loadMessages, store, threadTitle, toggleAgentList, viewOf } from '../lib/store.svelte';
  import AgentList from './AgentList.svelte';
  import Bubble from './Bubble.svelte';
  import Spinner from './Spinner.svelte';
  import StatusCard from './StatusCard.svelte';
  import { sameWorker, workerHue } from '../lib/worker';
  import { agents, ALL, filterRows, toAgent } from '../lib/rowfilter';

  const list = $derived(store.current ? (store.messages[store.current] ?? []) : []);
  const byId = $derived(new Map(list.map((m) => [m.id, m])));
  const answered = $derived(answeredIds(list));
  const replied = $derived(repliedIds(list));
  let el: HTMLDivElement | undefined = $state();
  const view = $derived(store.current ? viewOf(store.current) : 'all');
  // the in-thread filter (all, messages, subagent work, one agent), kept per thread
  const filter = $derived(store.current ? filterOf(store.current, view) : ALL);
  const shown = $derived(filterRows(list, filter));
  const workers = $derived(agents(list));
  // the agent list shows once the thread has subagents (or a filter is on)
  const hasList = $derived(workers.length > 0 || filter.show !== 'all');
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
    // only a new row that the filter shows moves the view down
    void shown.length;
    void shown[shown.length - 1]?.m.id;
    // another host, tab or filter: start at the bottom
    const tab = `${store.current}|${view}|${filter.show}|${filter.mine}|${filter.me}`;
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

<div class="flex min-h-0 flex-1">
  {#if hasList}
    <!-- desktop: the thread's agents as an inner left list, or a slim rail when collapsed -->
    {#if store.agentListHidden}
      <div class="hidden w-9 shrink-0 flex-col items-center gap-1 border-r border-line/60 pt-2 md:flex" data-agent-rail>
        <button class="rounded-md p-1.5 text-mute hover:bg-line/50 hover:text-ink" onclick={toggleAgentList} title="Show agents" aria-label="Show agents">
          <PanelLeftOpen size={14} strokeWidth={1.75} />
        </button>
        <span class="relative p-1.5 {filter.show === 'all' ? 'text-mute/60' : 'text-accent'}" title={filter.show === 'all' ? `${workers.length} agents` : 'Filtered'}>
          <Bot size={14} strokeWidth={1.75} />
        </span>
      </div>
    {:else}
      <aside class="hidden w-56 shrink-0 border-r border-line/60 bg-panel/40 md:block">
        <AgentList />
      </aside>
    {/if}
    <!-- phones: a drawer opened from the header -->
    {#if store.agentList}
      <div class="fixed inset-0 z-40 md:hidden" data-agent-drawer>
        <button class="absolute inset-0 bg-black/40" transition:fade={{ duration: 120 }} onclick={() => (store.agentList = false)} aria-label="Close agents"></button>
        <div class="safe-top-gap-sm absolute inset-y-0 left-0 w-72 max-w-[85vw] border-r border-line bg-panel shadow-xl" transition:fly={{ x: -288, duration: 160 }}>
          <AgentList drawer />
        </div>
      </div>
    {/if}
  {/if}
  <div class="relative flex min-h-0 min-w-0 flex-1 flex-col">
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
      {#each shown as { m, ctx }, i (m.id)}
        {#if ctx}
          <div class="opacity-75" data-ctx={ctx}>
            <div class="mb-0.5 px-1 text-[10px] tracking-wide text-mute uppercase {ctx === 'request' ? 'text-right' : ''}">{ctx === 'request' ? 'request' : 'assistant reply'}</div>
            <Bubble {m} quoted={m.reply_to ? byId.get(m.reply_to) : undefined} answered={answered.has(m.id)} replied={replied.has(m.id)} />
          </div>
        {:else if toAgent(m)}
          <div data-to-agent>
            <div class="mb-0.5 flex items-center justify-end gap-1 px-1 text-[10px] text-mute" style="color: hsl({workerHue(toAgent(m) ?? '')} 40% 62%)">
              <Bot size={11} /><span class="truncate">to {toAgent(m)}</span>
            </div>
            <Bubble {m} quoted={m.reply_to ? byId.get(m.reply_to) : undefined} answered={answered.has(m.id)} replied={replied.has(m.id)} />
          </div>
        {:else}
          <Bubble {m} cont={sameWorker(shown[i - 1]?.m, m)} quoted={m.reply_to ? byId.get(m.reply_to) : undefined} answered={answered.has(m.id)} replied={replied.has(m.id)} />
        {/if}
      {:else}
        {#if list.length}
          <p class="pt-16 text-center text-[12px] text-mute">Nothing in this thread matches the filter.</p>
        {:else if store.current && store.loading[store.current]}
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
</div>
