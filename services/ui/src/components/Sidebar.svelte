<script lang="ts">
  import { Battery, BatteryCharging, Bell, Bot, BellOff, Check, ChevronDown, Clock, Cpu, Eye, EyeOff, Keyboard, Pencil, Command, MemoryStick, Moon, PanelLeftClose, RotateCw, SquareTerminal, Sun, Hourglass } from '@lucide/svelte';
  import { hostState, processCounts } from '../lib/effort';
  import { hostLine, stateDot, workAgents } from '../lib/status';
  import { hostLabel } from '../lib/sidebar';
  import { renameHost, select, sidebarHosts, store, toggleHidden, toggleMute, toggleSidebar, toggleTheme } from '../lib/store.svelte';
  import { batteryTone, isStale, systemTitle, tone } from '../lib/system';
  import AppIcon from './AppIcon.svelte';
  import Logo from './Logo.svelte';

  const hiddenCount = $derived(store.hosts.filter((h) => store.hidden.includes(h.name)).length);
</script>

<aside class="flex h-full w-full flex-col bg-panel">
  <div class="safe-top-gap flex items-center gap-2 px-4 pb-2">
    <Logo class="size-6" />
    <span class="text-[13px] font-semibold tracking-tight">Agent Hub</span>
    <span
      class="ml-1 size-1.5 rounded-full {store.connected ? 'bg-idle' : 'bg-danger'}"
      title={store.connected ? 'Live' : 'Reconnecting'}
    ></span>
    <div class="ml-auto flex items-center gap-0.5 text-mute">
      <button class="rounded-md p-1.5 hover:bg-line/50" title="Command palette (Ctrl/Cmd+K)" onclick={() => (store.palette = 'all')}>
        <Command size={14} />
      </button>
      <button class="hidden rounded-md p-1.5 hover:bg-line/50 md:block" title="Shortcuts (?)" onclick={() => (store.help = true)}>
        <Keyboard size={14} />
      </button>
      <!-- desktop only: phones close the drawer instead -->
      <button class="hidden rounded-md p-1.5 hover:bg-line/50 md:block" title="Hide sidebar (Ctrl/Cmd+B)" aria-label="Hide sidebar" onclick={toggleSidebar}>
        <PanelLeftClose size={14} strokeWidth={1.75} />
      </button>
      <!-- phones: the top bar has no room for the theme button -->
      <button class="rounded-md p-1.5 hover:bg-line/50 md:hidden" title="Theme" aria-label="Theme" onclick={toggleTheme}>
        {#if store.dark}<Sun size={14} />{:else}<Moon size={14} />{/if}
      </button>
      <button class="rounded-md p-1.5 hover:bg-line/50 md:hidden" title="Reload" aria-label="Reload" onclick={() => location.reload()}>
        <RotateCw size={14} />
      </button>
    </div>
  </div>

  <div class="px-4 pt-2 pb-1 text-[10px] font-medium tracking-wider text-mute uppercase">Assistants</div>
  <nav class="scroll-thin flex-1 space-y-0.5 overflow-y-auto px-2">
    {#each sidebarHosts() as h, i (h.name)}
      {@const active = workAgents(h).length}
      {@const procs = processCounts(h).total}
      {@const st = hostState(h)}
      {@const line = hostLine(h, st, store.now)}
      {@const muted = store.muted.includes(h.name)}
      {@const hidden = store.hidden.includes(h.name)}
      <div
        class="group flex w-full items-center rounded-lg transition-colors
          {h.name === store.current ? 'bg-accent-soft text-ink' : 'hover:bg-line/40'} {hidden ? 'opacity-60' : ''}"
      >
        <button class="flex min-w-0 flex-1 items-center gap-2.5 py-2 pr-1 pl-2.5 text-left" onclick={() => select(h.name)}>
          <span class="relative flex size-7 shrink-0 items-center justify-center rounded-md bg-raised text-[11px] font-semibold text-accent uppercase ring-1 ring-line">
            {hostLabel(h).slice(0, 2)}
            <span class="absolute -right-0.5 -bottom-0.5 size-2 rounded-full ring-2 ring-panel {stateDot(st)}"></span>
          </span>
          <span class="min-w-0 flex-1">
            <!-- the stats wrap under the name when the sidebar is too narrow for both -->
            <span class="flex flex-wrap items-center gap-x-1.5">
              <span class="max-w-full min-w-0 truncate text-[12.5px] font-medium" title={h.display_name ? h.name : undefined}>{hostLabel(h)}</span>
              {#if h.system}
                {@const stale = isStale(h.system, store.now)}
                <span class="ml-auto flex shrink-0 items-center gap-1.5 font-mono text-[9.5px] tabular-nums" title={systemTitle(h.system, store.now)} data-system>
                  <span class="flex items-center gap-0.5 {tone(h.system.cpu, stale)}"><Cpu size={10} strokeWidth={1.75} />{Math.round(h.system.cpu)}%</span>
                  <span class="flex items-center gap-0.5 {tone(h.system.mem, stale)}"><MemoryStick size={10} strokeWidth={1.75} />{Math.round(h.system.mem)}%</span>
                  {#if h.system.battery}
                    {@const bat = h.system.battery}
                    <span class="flex items-center gap-0.5 {batteryTone(bat, stale)}" data-battery={bat.plugged ? 'charging' : 'battery'}>
                      {#if bat.plugged}<BatteryCharging size={11} strokeWidth={1.75} />{:else}<Battery size={11} strokeWidth={1.75} />{/if}{bat.percent}%
                    </span>
                  {/if}
                </span>
              {/if}
            </span>
            <span class="flex items-start gap-1.5 text-[11px] text-mute">
              {#if line.kind !== 'state'}
                <!-- up to two lines: one line in the narrow desktop sidebar only showed "Waiting for CI on…" -->
                <span class="flex min-w-0 items-start gap-0.5" title={`${line.kind === 'waiting' ? 'Waiting' : line.kind === 'done' ? 'Done' : 'Now'}: ${line.agents ? `${line.agents} running · ` : ''}${line.text}`} data-sidebar-line={line.kind}>
                  {#if line.agents}<span class="flex shrink-0 items-center gap-0.5 tabular-nums" data-agents={line.agents}>{line.agents}<Bot size={10} class="mt-px" /></span>{:else if line.sched}<Clock size={10} class="mt-[3px] shrink-0" />{:else if line.kind === 'waiting'}<Hourglass size={10} class="mt-[3px] shrink-0" />{:else if line.kind === 'done'}<Check size={10} class="mt-[3px] shrink-0" />{/if}
                  <span class="line-clamp-4 min-w-0 leading-snug break-words">{line.text}</span>
                  {#if line.more}<span class="shrink-0 opacity-70">+{line.more}</span>{/if}
                  {#if line.kind === 'step' && active && !line.agents}<span class="flex shrink-0 items-center gap-0.5 opacity-70" title={`${active} running`}><Bot size={10} class="mt-px" />{active}</span>{/if}
                </span>
              {:else}
                <span class="truncate">{st}{active ? ` · ${active} running` : ''}</span>
              {/if}
              {#if procs}
                <span class="flex shrink-0 items-center gap-0.5 opacity-60" title={`${procs} background ${procs === 1 ? 'process' : 'processes'}`}>
                  <SquareTerminal size={10} />{procs}
                </span>
              {/if}
            </span>
          </span>
          {#if h.unread && h.name !== store.current}
            <span class="rounded-full px-1.5 py-px text-[10px] font-semibold text-panel {muted ? 'bg-mute/60' : 'bg-accent'}">{h.unread}</span>
          {:else if i < 9}
            <span class="hidden text-[10px] text-mute/70 group-hover:inline md:inline-block md:opacity-0 md:group-hover:opacity-100">⌘{i + 1}</span>
          {/if}
        </button>
        <button
          class="shrink-0 rounded-md p-1.5 text-mute/40 transition-opacity hover:bg-line/50 hover:text-ink md:opacity-0 md:group-hover:opacity-100 md:focus-visible:opacity-100"
          title={`Rename ${h.name} in the app (routing keeps "${h.name}")`}
          aria-label={`Rename ${h.name}`}
          onclick={() => renameHost(h.name)}
        >
          <Pencil size={13} strokeWidth={1.75} />
        </button>
        <button
          class="shrink-0 rounded-md p-1.5 transition-opacity hover:bg-line/50 hover:text-ink
            {hidden ? 'text-mute/70' : 'text-mute/40 md:opacity-0 md:group-hover:opacity-100 md:focus-visible:opacity-100'}"
          title={hidden ? `Show ${h.name} in the sidebar` : `Hide ${h.name} from the sidebar on all devices`}
          aria-label={hidden ? `Unhide ${h.name}` : `Hide ${h.name}`}
          onclick={() => toggleHidden(h.name)}
        >
          {#if hidden}<Eye size={13} strokeWidth={1.75} />{:else}<EyeOff size={13} strokeWidth={1.75} />{/if}
        </button>
        <button
          class="mr-1 shrink-0 rounded-md p-1.5 transition-opacity hover:bg-line/50 hover:text-ink
            {muted ? 'text-mute/70' : 'text-mute/40 md:opacity-0 md:group-hover:opacity-100 md:focus-visible:opacity-100'}"
          title={muted ? `Unmute ${h.name}` : `Mute ${h.name} on all devices`}
          aria-label={muted ? `Unmute ${h.name}` : `Mute ${h.name}`}
          aria-pressed={muted}
          onclick={() => toggleMute(h.name)}
        >
          {#if muted}<BellOff size={13} strokeWidth={1.75} />{:else}<Bell size={13} strokeWidth={1.75} />{/if}
        </button>
      </div>
    {:else}
      {#if !store.hosts.length}
        <p class="px-3 py-6 text-[12px] leading-relaxed text-mute">
          No assistants yet. Start a node on a laptop and it shows up here.
        </p>
      {/if}
    {/each}
    {#if hiddenCount}
      <button
        class="flex w-full items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] text-mute hover:bg-line/40 hover:text-ink"
        title={store.showHidden ? 'Leave hidden assistants out' : 'List hidden assistants'}
        aria-expanded={store.showHidden}
        onclick={() => (store.showHidden = !store.showHidden)}
      >
        <EyeOff size={12} strokeWidth={1.75} />{hiddenCount} hidden
        <ChevronDown size={12} class="transition-transform {store.showHidden ? 'rotate-180' : ''}" />
      </button>
    {/if}
  </nav>
  {#if store.links.length}
    <div class="border-t border-line px-2 pt-2 pb-2">
      <div class="px-2 pb-1.5 text-[10px] font-medium tracking-wider text-mute uppercase">Apps</div>
      <div class="grid grid-cols-5 gap-1">
        {#each store.links as l, i (i)}
          <a
            href={l.url}
            target="_blank"
            rel="noopener"
            class="group flex min-w-0 flex-col items-center gap-1 rounded-lg px-0.5 py-1.5 hover:bg-line/40"
            title={l.url}
          >
            <span class="flex size-9 items-center justify-center rounded-xl bg-raised text-accent ring-1 ring-line group-hover:ring-accent/40">
              <AppIcon name={l.icon} size={17} />
            </span>
            <span class="w-full truncate text-center text-[10px] text-mute group-hover:text-ink">{l.name}</span>
          </a>
        {/each}
      </div>
    </div>
  {/if}
  {#if store.me?.login}
    <div class="safe-bottom border-t border-line px-4 pt-2 text-[11px] text-mute">{store.me.login}</div>
  {/if}
</aside>
