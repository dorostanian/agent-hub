<script lang="ts">
  import { Archive, Bot, Check, ChevronDown, Clock, ListChecks, Menu, Moon, PanelLeftOpen, RotateCw, Search, Settings, SquareTerminal, Sun, UserRound } from '@lucide/svelte';
  import { clearSummarize, currentHost, filterOf, store, toggleChecklist, toggleSidebar, toggleTheme, viewOf } from '../lib/store.svelte';
  import { agents } from '../lib/rowfilter';
  import { checklistOf } from '../lib/checklist';
  import { hostLabel } from '../lib/sidebar';
  import { groupRuns, runLabel, splitFinished } from '../lib/group';
  import { clock, elapsed } from '../lib/util';
  import { hostState, levelTone, needsYouCount, processCounts, shortModel } from '../lib/effort';
  import { hostLine, workAgents } from '../lib/status';
  import { accountTitle } from '../lib/usage';
  import ConnectorsPill from './ConnectorsPill.svelte';
  import EffortIcon from './EffortIcon.svelte';
  import NeedsYouButton from './NeedsYouButton.svelte';
  import Processes from './Processes.svelte';
  import StatePill from './StatePill.svelte';
  import UsagePill from './UsagePill.svelte';

  const host = $derived(currentHost());
  const all = $derived(host?.agents?.active ?? []);
  const active = $derived(host ? workAgents(host) : []);
  // the same state and line as the sidebar and the status line
  const st = $derived(host ? hostState(host) : 'unknown');
  const line = $derived(host ? hostLine(host, st, store.now) : null);
  const scheduled = $derived(all.filter((a) => a.kind === 'scheduled'));
  const finished = $derived(host?.agents?.finished ?? []);
  const done = $derived(splitFinished(finished, store.now));
  const schedRuns = $derived(groupRuns(finished.filter((a) => a.kind === 'scheduled')));
  const procs = $derived(host ? processCounts(host).total : 0);
  const plan = $derived(host?.system?.usage);
  const acct = $derived(host?.system?.account);
  // the open thread tab's checklist (none on All); the panel button shows on All too, for the status
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  const todo = $derived(checklistOf(thread).open.length);
  // phones: the thread's agent list opens as a drawer from here
  const filtered = $derived(host ? filterOf(host.name, view).show !== 'all' : false);
  const agentCount = $derived(host ? agents(store.messages[host.name] ?? []).length : 0);
  function clearThread() {
    if (!host || !thread) return;
    const msg = `Clear + summarize "${thread.title}"?\n\n${hostLabel(host)} writes a summary of this thread as a new pin, then archives the messages. Archived messages stay searchable and can be restored (hub-thread unarchive t${thread.id}).`;
    if (confirm(msg)) clearSummarize(host.name, thread.id);
  }
  let showDone = $state(false);
  let showSched = $state(false);
  let showProcs = $state(false);
</script>

{#if host}
  <header class="safe-top-gap-sm z-10 border-b border-line bg-panel/85 backdrop-blur">
    <div class="flex items-center gap-1.5 px-3 py-2 sm:gap-2 md:px-4">
      <button class="relative -ml-1 rounded-md p-1.5 text-mute hover:bg-line/50 md:hidden" onclick={() => (store.sidebar = true)} aria-label="Hosts">
        <Menu size={17} />
        {#if store.hosts.some((h) => h.unread && h.name !== store.current)}
          <span class="absolute top-1 right-1 size-1.5 rounded-full bg-accent"></span>
        {/if}
      </button>
      {#if store.sidebarHidden}
        <!-- desktop: the sidebar is hidden, this brings it back -->
        <button class="-ml-1 hidden rounded-md p-1.5 text-mute hover:bg-line/50 md:block" onclick={toggleSidebar} title="Show sidebar (Ctrl/Cmd+B)" aria-label="Show sidebar">
          <PanelLeftOpen size={15} strokeWidth={1.75} />
        </button>
      {/if}
      <!-- narrow phone: the name truncates; clipping is only a last resort -->
      <div class="min-w-0 overflow-hidden">
        <!-- phones: name, state and account on one line, the usage and connector chips on a line under it;
             md and up: the wrappers dissolve (contents) into one line as before -->
        <div class="flex flex-col gap-1 md:flex-row md:items-center md:gap-2">
          <div class="flex min-w-0 items-center gap-1.5 sm:gap-2 md:contents">
            <h1 class="max-w-[40vw] min-w-0 truncate text-[14px] font-semibold tracking-tight" title={host.display_name ? host.name : undefined}>{hostLabel(host)}</h1>
            <StatePill state={st} online={host.online} {line} needsYou={needsYouCount(host)} />
            {#if acct}
              <!-- which subscription runs it: B = the backup after A hit its usage limit; never shrinks -->
              <span
                class="inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium {acct.active === 'B' ? 'text-accent bg-accent/15' : 'text-mute bg-line/60'}"
                title={accountTitle(acct, store.now)}
                aria-label={`Account ${acct.active}`}
              >
                <UserRound size={10} class="hidden shrink-0 md:block" />{acct.active}
              </span>
            {/if}
          </div>
          {#if plan || host.connector_alerts?.length}
            <div class="flex min-w-0 items-center gap-1.5 sm:gap-2 md:contents">
              {#if plan}<UsagePill {plan} />{/if}
              {#if host.connector_alerts?.length}<ConnectorsPill alerts={host.connector_alerts} />{/if}
              {#if !host.online && host.last_seen}
                <span class="truncate text-[10.5px] text-mute md:hidden" title={`last seen ${clock(host.last_seen)}`}>seen {clock(host.last_seen)}</span>
              {/if}
            </div>
          {/if}
        </div>
        {#if !host.online && host.last_seen}
          <div class="text-[10.5px] text-mute {plan || host.connector_alerts?.length ? 'hidden md:block' : ''}">last seen {clock(host.last_seen)}</div>
        {/if}
      </div>
      <div class="ml-auto flex items-center gap-1">
        <button
          class="relative rounded-lg p-1.5 hover:bg-line/50 {todo ? 'text-accent' : 'text-mute/60'}
            {store.checklistSheet ? 'bg-line/50' : store.checklistShown ? 'md:bg-line/50' : ''}"
          onclick={toggleChecklist}
          title={todo ? `Checklist: ${todo} open` : thread ? 'Status and checklist' : 'Status'}
          aria-label={todo ? `Checklist: ${todo} open` : thread ? 'Status and checklist' : 'Status'}
          data-checklist-toggle
        >
          <ListChecks size={15} strokeWidth={1.75} />
          {#if todo}
            <span class="pointer-events-none absolute -top-0.5 -right-0.5 min-w-[15px] rounded-full bg-accent px-1 text-center text-[9.5px] leading-[15px] font-semibold text-panel tabular-nums ring-2 ring-panel">{todo > 9 ? '9+' : todo}</span>
          {/if}
        </button>
        {#if thread}
          <button class="rounded-lg p-1.5 text-mute/70 hover:bg-line/50 hover:text-mute" onclick={clearThread} title="Clear + summarize" aria-label="Clear + summarize">
            <Archive size={15} strokeWidth={1.75} />
          </button>
        {/if}
        {#if agentCount || filtered}
          <button
            class="relative rounded-lg p-1.5 hover:bg-line/50 md:hidden {filtered ? 'text-accent' : 'text-mute'}"
            onclick={() => (store.agentList = true)}
            title="Agents"
            aria-label="Agents"
            data-agent-list-toggle
          >
            <Bot size={15} strokeWidth={1.75} />
            {#if filtered}<span class="pointer-events-none absolute top-1 right-1 size-1.5 rounded-full bg-accent ring-2 ring-panel"></span>{/if}
          </button>
        {/if}
        <NeedsYouButton />
        <button class="rounded-lg p-1.5 text-mute hover:bg-line/50" onclick={() => (store.search = true)} title="Search messages" aria-label="Search messages">
          <Search size={15} />
        </button>
        <!-- phones: theme sits in the hosts drawer, no room here -->
        <button class="hidden rounded-lg p-1.5 text-mute hover:bg-line/50 md:block" onclick={toggleTheme} title="Theme" aria-label="Theme">
          {#if store.dark}<Sun size={15} />{:else}<Moon size={15} />{/if}
        </button>
        <button class="rounded-lg p-1.5 text-mute hover:bg-line/50" onclick={() => (store.settings = true)} title="Settings">
          <Settings size={15} />
        </button>
        <button class="rounded-lg p-1.5 text-mute hover:bg-line/50 md:hidden" onclick={() => location.reload()} title="Reload" aria-label="Reload">
          <RotateCw size={15} />
        </button>
      </div>
    </div>

    {#if all.length || finished.length || procs}
      <div class="no-scrollbar flex items-stretch gap-1.5 overflow-x-auto px-3 pb-2 md:px-4">
        {#each active as a (a.id)}
          <button
            class="group flex max-w-[260px] min-w-[180px] shrink-0 flex-col rounded-lg border border-line bg-raised px-2.5 py-1.5 text-left hover:border-accent/50"
            onclick={() => (store.agent = a.id)}
          >
            <span class="flex items-center gap-1.5 text-[11.5px] font-medium">
              <Bot size={12} class="shrink-0 text-accent" />
              <span class="truncate">{a.description || a.id}</span>
              <span class="ml-auto shrink-0 font-mono text-[10px] text-mute tabular-nums">{elapsed(a.started_at, store.now)}</span>
            </span>
            <span class="mt-0.5 truncate text-[10.5px] text-mute">
              {#if a.effort}<span class="mr-0.5 inline-flex items-center gap-0.5 align-[-1px] {levelTone(a.effort)}" title="Effort of its latest request"><EffortIcon level={a.effort} size={9} />{a.effort}</span>{/if}
              {#if a.model}<span class="mr-0.5 opacity-80" title={a.model}>{shortModel(a.model)}</span>{/if}
              <span class="text-accent/80">{a.type}</span>{a.last_activity ? ` · ${a.last_activity}` : ''}
            </span>
          </button>
        {/each}
        {#each done.recent as g (g.key)}
          <button
            class="flex max-w-[220px] shrink-0 items-center gap-1 self-center rounded-md border border-dashed border-line px-2 py-1 text-[11px] text-mute hover:text-ink"
            onclick={() => (store.agent = g.latest.id)}
            title={`finished ${g.last_at ? clock(g.last_at) : ''}`}
          >
            <Check size={11} class="shrink-0" />
            <span class="truncate">{g.label}</span>
            {#if g.count > 1}<span class="shrink-0 opacity-70">×{g.count}</span>{/if}
          </button>
        {/each}
        {#if scheduled.length || schedRuns.length}
          <button
            class="flex shrink-0 items-center gap-1 self-center rounded-full border border-line/70 px-2 py-0.5 text-[10.5px] text-mute/80 hover:bg-line/40
              {showSched ? 'bg-line/40' : ''}"
            onclick={() => (showSched = !showSched)}
            title="Scheduled background jobs"
          >
            <Clock size={11} />
            {scheduled.length ? `${scheduled.length} scheduled` : 'scheduled'}
            <ChevronDown size={11} class="transition-transform {showSched ? 'rotate-180' : ''}" />
          </button>
        {/if}
        {#if procs}
          <button
            class="flex shrink-0 items-center gap-1 self-center rounded-full border border-line/70 px-2 py-0.5 text-[10.5px] text-mute/80 hover:bg-line/40
              {showProcs ? 'bg-line/40' : ''}"
            onclick={() => (showProcs = !showProcs)}
            title="Background processes (dev servers, tunnels, watchers), not work"
          >
            <SquareTerminal size={11} />
            {procs} {procs === 1 ? 'process' : 'processes'}
            <ChevronDown size={11} class="transition-transform {showProcs ? 'rotate-180' : ''}" />
          </button>
        {/if}
        {#if done.restCount}
          <button
            class="flex shrink-0 items-center gap-1 rounded-lg px-2 text-[11px] text-mute hover:bg-line/40"
            onclick={() => (showDone = !showDone)}
          >
            {done.restCount} done <ChevronDown size={12} class="transition-transform {showDone ? 'rotate-180' : ''}" />
          </button>
        {/if}
      </div>
      {#if showSched && (scheduled.length || schedRuns.length)}
        <div class="no-scrollbar flex gap-1.5 overflow-x-auto px-3 pb-2 md:px-4">
          {#each scheduled as a (a.id)}
            <button
              class="flex max-w-[240px] shrink-0 items-center gap-1 rounded-md border border-line/70 px-2 py-1 text-[11px] text-mute hover:text-ink"
              onclick={() => (store.agent = a.id)}
              title={a.last_activity}
            >
              <Clock size={11} class="shrink-0 animate-pulse" />
              <span class="truncate">{runLabel(a.description || a.id)}</span>
              <span class="shrink-0 font-mono text-[10px] tabular-nums opacity-70">{elapsed(a.started_at, store.now)}</span>
            </button>
          {/each}
          {#each schedRuns as g (g.key)}
            <button
              class="flex max-w-[280px] shrink-0 items-center gap-1 rounded-md border border-dashed border-line/70 px-2 py-1 text-[11px] text-mute/70 hover:text-ink"
              onclick={() => (store.agent = g.latest.id)}
            >
              <Clock size={11} class="shrink-0" />
              <span class="truncate">{g.label}</span>
              <span class="shrink-0">{g.count > 1 ? `×${g.count} · ` : ''}last {g.last_at ? clock(g.last_at) : '?'}</span>
            </button>
          {/each}
        </div>
      {/if}
      {#if showProcs && procs}
        <div class="scroll-thin max-h-[40dvh] overflow-y-auto px-1.5 pb-2 md:px-2.5">
          <Processes label={false} />
        </div>
      {/if}
      {#if showDone && done.rest.length}
        <div class="no-scrollbar flex gap-1.5 overflow-x-auto px-3 pb-2 md:px-4">
          {#each done.rest as g (g.key)}
            <button
              class="flex max-w-[260px] shrink-0 items-center gap-1 rounded-md border border-dashed border-line px-2 py-1 text-[11px] text-mute hover:text-ink"
              onclick={() => (store.agent = g.latest.id)}
            >
              <Check size={11} class="shrink-0" />
              <span class="truncate">{g.label}</span>
              {#if g.count > 1}<span class="shrink-0 opacity-70">×{g.count}</span>{/if}
            </button>
          {/each}
        </div>
      {/if}
    {/if}
  </header>
{/if}
