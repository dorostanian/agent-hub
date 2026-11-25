<script lang="ts">
  import { ArrowDown, Bot, ListFilter, MessageSquare, MessagesSquare } from '@lucide/svelte';
  import { tick } from 'svelte';
  import { fade } from 'svelte/transition';
  import { answeredIds } from '../lib/receipts';
  import { repliedIds } from '../lib/status';
  import { awayFromBottom, stamp } from '../lib/util';
  import { filterOf, loadMessages, setFilter, store, threadTitle, viewOf } from '../lib/store.svelte';
  import Bubble from './Bubble.svelte';
  import Spinner from './Spinner.svelte';
  import StatusCard from './StatusCard.svelte';
  import { sameWorker, workerHue } from '../lib/worker';
  import { agents, ALL, filterRows, onWork as workView, toAgent, type RowFilter } from '../lib/rowfilter';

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
  const workCount = $derived(workers.reduce((n, [, c]) => n + c, 0));
  const pick = (f: RowFilter) => store.current && setFilter(store.current, view, f);
  const onWork = $derived(workView(filter));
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
    const tab = `${store.current}|${view}|${filter.show}|${filter.mine}`;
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
    {#if workers.length || filter.show !== 'all'}
      {@const chip = 'flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] transition-colors'}
      {@const on = 'border-accent/40 bg-accent/10 text-ink'}
      {@const off = 'border-line text-mute hover:text-ink'}
      <div class="sticky top-0 z-10 border-b border-line/60 bg-bg/85 backdrop-blur-sm" data-row-filter>
        <div class="scroll-thin mx-auto flex w-full max-w-3xl items-center gap-1.5 overflow-x-auto px-3 py-1.5 md:px-6">
          <ListFilter size={13} strokeWidth={1.75} class="shrink-0 text-mute" aria-hidden="true" />
          <button class="{chip} {filter.show === 'all' ? on : off}" aria-pressed={filter.show === 'all'} onclick={() => pick({ show: 'all', mine: filter.mine })}>
            All <span class="tabular-nums opacity-60">{list.length}</span>
          </button>
          <button class="{chip} {filter.show === 'messages' ? on : off}" aria-pressed={filter.show === 'messages'} title="Messages without subagent rows" onclick={() => pick({ show: 'messages', mine: filter.mine })}>
            <MessageSquare size={11} strokeWidth={1.75} />Messages <span class="tabular-nums opacity-60">{list.length - workCount}</span>
          </button>
          <button class="{chip} {filter.show === 'work' ? on : off}" aria-pressed={filter.show === 'work'} title="Only subagent progress rows" onclick={() => pick({ show: 'work', mine: filter.mine })}>
            <Bot size={11} strokeWidth={1.75} />Subagents <span class="tabular-nums opacity-60">{workCount}</span>
          </button>
          {#if workers.length}
            <select
              class="{chip} max-w-40 truncate bg-transparent {filter.show.startsWith('agent:') ? on : off}"
              aria-label="Only one agent's rows"
              value={filter.show.startsWith('agent:') ? filter.show : ''}
              onchange={(e) => {
                const v = (e.currentTarget as HTMLSelectElement).value;
                pick({ show: v || 'work', mine: filter.mine });
              }}
            >
              <option value="">Agent…</option>
              {#each workers as [name, n, at] (name)}
                <option value="agent:{name}">{name} ({n}){at ? ` · ${stamp(at, Date.now())}` : ''}</option>
              {/each}
            </select>
          {/if}
          {#if onWork}
            <button class="{chip} {filter.mine ? on : off}" aria-pressed={filter.mine} title="Also show the request each agent works on and the assistant's replies to it" onclick={() => pick({ show: filter.show, mine: !filter.mine })}>
              <MessagesSquare size={11} strokeWidth={1.75} />with request and replies
            </button>
          {/if}
        </div>
      </div>
    {/if}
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
