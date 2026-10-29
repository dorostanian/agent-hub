<script lang="ts">
  import { Bot, ChevronDown, Menu, OctagonX, Settings } from '@lucide/svelte';
  import { currentHost, interrupt, store } from '../lib/store.svelte';
  import { clock, elapsed } from '../lib/util';
  import StatePill from './StatePill.svelte';

  const host = $derived(currentHost());
  const active = $derived(host?.agents?.active ?? []);
  const finished = $derived(host?.agents?.finished ?? []);
  let showDone = $state(false);
</script>

{#if host}
  <header class="safe-top z-10 border-b border-line bg-panel/85 backdrop-blur">
    <div class="flex items-center gap-2 px-3 py-2 md:px-4">
      <button class="relative -ml-1 rounded-md p-1.5 text-mute hover:bg-line/50 md:hidden" onclick={() => (store.sidebar = true)} aria-label="Hosts">
        <Menu size={17} />
        {#if store.hosts.some((h) => h.unread && h.name !== store.current)}
          <span class="absolute top-1 right-1 size-1.5 rounded-full bg-accent"></span>
        {/if}
      </button>
      <div class="min-w-0">
        <div class="flex items-center gap-2">
          <h1 class="truncate text-[14px] font-semibold tracking-tight">{host.name}</h1>
          <StatePill state={host.master_state} online={host.online} />
        </div>
        {#if !host.online && host.last_seen}
          <div class="text-[10.5px] text-mute">last seen {clock(host.last_seen)}</div>
        {/if}
      </div>
      <div class="ml-auto flex items-center gap-1">
        <button
          class="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium transition-colors
            {host.master_state === 'busy' ? 'bg-danger/12 text-danger hover:bg-danger/20' : 'text-mute hover:bg-line/50'}"
          onclick={interrupt}
          title="Interrupt master (Ctrl/Cmd+Shift+I)"
        >
          <OctagonX size={14} /> <span class="hidden sm:inline">Interrupt</span>
        </button>
        <button class="rounded-lg p-1.5 text-mute hover:bg-line/50" onclick={() => (store.settings = true)} title="Host settings">
          <Settings size={15} />
        </button>
      </div>
    </div>

    {#if active.length || finished.length}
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
              <span class="text-accent/80">{a.type}</span>{a.last_activity ? ` · ${a.last_activity}` : ''}
            </span>
          </button>
        {/each}
        {#if finished.length}
          <button
            class="flex shrink-0 items-center gap-1 rounded-lg px-2 text-[11px] text-mute hover:bg-line/40"
            onclick={() => (showDone = !showDone)}
          >
            {finished.length} done <ChevronDown size={12} class="transition-transform {showDone ? 'rotate-180' : ''}" />
          </button>
        {/if}
      </div>
      {#if showDone}
        <div class="no-scrollbar flex gap-1.5 overflow-x-auto px-3 pb-2 md:px-4">
          {#each finished as a (a.id)}
            <button
              class="shrink-0 rounded-md border border-dashed border-line px-2 py-1 text-[11px] text-mute hover:text-ink"
              onclick={() => (store.agent = a.id)}
            >
              ✓ {a.description || a.id}
            </button>
          {/each}
        </div>
      {/if}
    {/if}
  </header>
{/if}
