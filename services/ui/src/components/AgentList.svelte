<script lang="ts">
  import { Bot, Layers, MessageSquare, MessagesSquare, PanelLeftClose, ScrollText, Trash2, UserRound, X } from '@lucide/svelte';
  import { currentHost, filterOf, send, setFilter, store, toast, toggleAgentList, viewOf } from '../lib/store.svelte';
  import { agentId, agents, ALL, onWork, selectedAgent, toggleAgent, type RowFilter } from '../lib/rowfilter';
  import { agentRows } from '../lib/rowdelete';
  import { longpress, stamp } from '../lib/util';
  import { summarizeText, workerHue } from '../lib/worker';
  import Spinner from './Spinner.svelte';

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

  // trash on hover (long-press on touch): every row of that agent, after the confirm dialog
  function askDelete(name: string) {
    if (store.current) store.rowDelete = agentRows(store.current, list, name, view);
  }

  // Summarize subagents: the assistant posts one sectioned message, a section per subagent with
  // its state, what it did and links to its deliverables ("[agents] summarize t<id>")
  function summarize() {
    send(summarizeText(view));
    toast('Sent to assistant');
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
      {@const shells = running ? (host?.agents?.active?.find((a) => a.description === name && !a.finished)?.shells ?? 0) : 0}
      <div class="group relative">
        <button class="{item} items-start pointer-fine:pr-7 {sel ? on : off}" aria-pressed={sel} title={`${name}${running ? ' · running' : ''}${shells ? ` · ${shells} shell${shells > 1 ? 's' : ''}` : ''}`} onclick={() => pick(toggleAgent(filter, name))} use:longpress={() => askDelete(name)} data-agent-item={name}>
          {#if running}
            <span class="mt-[3px] flex size-2.5 shrink-0" style="color: hsl({workerHue(name)} 45% 60%)" data-agent-busy><Spinner size={10} class="" label="running" /></span>
          {:else}
            <span class="mt-[5px] mx-0.5 size-1.5 shrink-0 rounded-full opacity-35" style="background: var(--mute)" aria-label="ended"></span>
          {/if}
          <span class="min-w-0 flex-1">
            <span class="block truncate leading-snug">{name}</span>
            <span class="block text-[10px] text-mute/80 tabular-nums">{n} {n === 1 ? 'row' : 'rows'}{at ? ` · ${stamp(at, store.now)}` : ''}</span>
          </span>
        </button>
        <button
          class="absolute top-1/2 right-1 -translate-y-1/2 rounded-md p-1 text-mute/70 opacity-0 transition-opacity group-hover:opacity-100 hover:bg-danger/10 hover:text-danger focus-visible:opacity-100 pointer-coarse:hidden"
          title="Delete all rows of {name}"
          aria-label="Delete all rows of {name}"
          data-agent-trash={name}
          onclick={() => askDelete(name)}
        ><Trash2 size={12} strokeWidth={1.75} /></button>
      </div>
    {:else}
      <p class="px-2 py-1 text-[11px] text-mute/70">No subagents in this thread.</p>
    {/each}
  </div>
  {#if workers.length}
    <div class="border-t border-line/60 p-1.5">
      <button class="{item} {off}" title="One message summarizing each subagent's work, with links to its deliverables" onclick={summarize} data-agent-summarize>
        <ScrollText size={12} strokeWidth={1.75} class="shrink-0" /><span class="flex-1">Summarize subagents</span>
      </button>
    </div>
  {/if}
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
