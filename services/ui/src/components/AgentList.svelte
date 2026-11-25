<script lang="ts">
  import { Bot, Layers, MessageSquare, MessagesSquare, PanelLeftClose, UserRound, X } from '@lucide/svelte';
  import { currentHost, filterOf, setFilter, store, toggleAgentList, viewOf } from '../lib/store.svelte';
  import { agentId, agents, ALL, onWork, selectedAgent, toggleAgent, type RowFilter } from '../lib/rowfilter';
  import { stamp } from '../lib/util';
  import { workerHue } from '../lib/worker';

  // The thread's in-thread filter as a list: All, Messages, Subagents, then each agent, newest first.
  // drawer: shown in the phone drawer (a close button, picking closes it)
  let { drawer = false }: { drawer?: boolean } = $props();

  const host = $derived(currentHost());
  const list = $derived(store.current ? (store.messages[store.current] ?? []) : []);
  const view = $derived(store.current ? viewOf(store.current) : 'all');
  const filter = $derived(store.current ? filterOf(store.current, view) : ALL);
  const workers = $derived(agents(list));
  const workCount = $derived(workers.reduce((n, [, c]) => n + c, 0));

  function pick(f: RowFilter) {
    if (store.current) setFilter(store.current, view, f);
    if (drawer) store.agentList = false;
  }

  const item = 'flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-[12px] transition-colors';
  const on = 'bg-accent/10 text-ink';
  const off = 'text-mute hover:bg-line/40 hover:text-ink';
</script>

<div class="flex h-full min-h-0 flex-col" data-agent-list>
  <div class="flex items-center gap-1.5 px-3 pt-2.5 pb-1.5 text-[10.5px] font-medium tracking-wide text-mute uppercase">
    <Bot size={12} strokeWidth={1.75} />
    <span class="flex-1">Agents</span>
    {#if drawer}
      <button class="-mr-1 rounded-md p-1 hover:bg-line/50 hover:text-ink" onclick={() => (store.agentList = false)} aria-label="Close agents"><X size={14} strokeWidth={1.75} /></button>
    {:else}
      <button class="-mr-1 rounded-md p-1 hover:bg-line/50 hover:text-ink" onclick={toggleAgentList} title="Collapse agents" aria-label="Collapse agents"><PanelLeftClose size={14} strokeWidth={1.75} /></button>
    {/if}
  </div>
  <div class="space-y-px px-1.5">
    <button class="{item} {filter.show === 'all' ? on : off}" aria-pressed={filter.show === 'all'} onclick={() => pick({ ...filter, show: 'all' })}>
      <Layers size={12} strokeWidth={1.75} class="shrink-0" /><span class="flex-1">All</span><span class="text-[10.5px] tabular-nums opacity-60">{list.length}</span>
    </button>
    <button class="{item} {filter.show === 'messages' ? on : off}" aria-pressed={filter.show === 'messages'} title="Messages without subagent rows" onclick={() => pick({ ...filter, show: 'messages' })}>
      <MessageSquare size={12} strokeWidth={1.75} class="shrink-0" /><span class="flex-1">Messages</span><span class="text-[10.5px] tabular-nums opacity-60">{list.length - workCount}</span>
    </button>
    <button class="{item} {filter.show === 'work' ? on : off}" aria-pressed={filter.show === 'work'} title="Only subagent rows" onclick={() => pick({ ...filter, show: 'work' })}>
      <Bot size={12} strokeWidth={1.75} class="shrink-0" /><span class="flex-1">Subagents</span><span class="text-[10.5px] tabular-nums opacity-60">{workCount}</span>
    </button>
  </div>
  <div class="mx-3 my-1.5 border-t border-line/60"></div>
  <div class="scroll-thin min-h-0 flex-1 space-y-px overflow-y-auto px-1.5 pb-2">
    {#each workers as [name, n, at] (name)}
      {@const sel = filter.show === `agent:${name}`}
      {@const running = !!agentId(name, host?.agents?.active)}
      <button class="{item} items-start {sel ? on : off}" aria-pressed={sel} title={`${name}${running ? ' · running' : ''}`} onclick={() => pick(toggleAgent(filter, name))} data-agent-item={name}>
        <span
          class="mt-[5px] size-1.5 shrink-0 rounded-full {running ? 'animate-pulse' : 'opacity-35'}"
          style="background: {running ? `hsl(${workerHue(name)} 45% 60%)` : 'var(--mute)'}"
          aria-label={running ? 'running' : 'ended'}
        ></span>
        <span class="min-w-0 flex-1">
          <span class="block truncate leading-snug">{name}</span>
          <span class="block text-[10px] text-mute/80 tabular-nums">{n} {n === 1 ? 'row' : 'rows'}{at ? ` · ${stamp(at, store.now)}` : ''}</span>
        </span>
      </button>
    {:else}
      <p class="px-2 py-1 text-[11px] text-mute/70">No subagents in this thread.</p>
    {/each}
  </div>
  {#if onWork(filter)}
    <div class="border-t border-line/60 p-1.5">
      <button class="{item} {filter.mine ? on : off}" aria-pressed={filter.mine} title="Also show the request each agent works on and the assistant's replies to it" onclick={() => store.current && setFilter(store.current, view, { ...filter, mine: !filter.mine })}>
        <MessagesSquare size={12} strokeWidth={1.75} class="shrink-0" /><span class="flex-1">with request and replies</span>
      </button>
      {#if selectedAgent(filter)}
        <button class="{item} {filter.me ? on : off}" aria-pressed={filter.me} title="Also show the messages you typed in this thread" onclick={() => store.current && setFilter(store.current, view, { ...filter, me: !filter.me })}>
          <UserRound size={12} strokeWidth={1.75} class="shrink-0" /><span class="flex-1">with my messages</span>
        </button>
      {/if}
    </div>
  {/if}
</div>
