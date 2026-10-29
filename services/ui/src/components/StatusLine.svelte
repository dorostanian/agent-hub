<script lang="ts">
  import { Bot, Check, ChevronUp, Clock } from '@lucide/svelte';
  import { hostState } from '../lib/effort';
  import { currentHost, store } from '../lib/store.svelte';
  import { groupRuns, runLabel } from '../lib/group';
  import { clock, elapsed, ts } from '../lib/util';
  import Processes from './Processes.svelte';
  import StatusCard from './StatusCard.svelte';

  const host = $derived(currentHost());
  const all = $derived(host?.agents?.active ?? []);
  const active = $derived(all.filter((a) => a.kind !== 'scheduled'));
  const scheduled = $derived(all.filter((a) => a.kind === 'scheduled'));
  const finished = $derived(host?.agents?.finished ?? []);
  // work and scheduled runs grouped separately, work first
  const runs = $derived([
    ...groupRuns(finished.filter((a) => a.kind !== 'scheduled')),
    ...groupRuns(finished.filter((a) => a.kind === 'scheduled')),
  ]);
  const mode = $derived(host ? hostState(host) : 'unknown');
  const label = $derived(
    { busy: 'Busy', working: 'Working', waiting: 'Waiting', idle: 'Idle', compacting: 'Compacting', offline: 'Offline' }[mode] ?? 'Unknown',
  );
  const dot = $derived(
    { busy: 'bg-busy', working: 'bg-busy', waiting: 'bg-mute/60', idle: 'bg-idle', compacting: 'bg-compact' }[mode] ?? 'bg-mute/60',
  );
  const latest = $derived([...active].sort((a, b) => ts(b.last_at) - ts(a.last_at))[0]);
  const working = $derived(mode === 'busy' || mode === 'compacting');
  const masterSched = $derived(working && host?.activity?.kind === 'scheduled');
  // scheduled jobs only surface when no real work is running
  const schedOnly = $derived(!active.length && (!working || masterSched));

  // Idle: the newer of the master's last activity and the last finished subagent, work first.
  const lastDone = $derived.by(() => {
    const ml = host?.activity?.last;
    const m = ml?.kind === 'scheduled' ? null : ml;
    const f = finished.find((a) => a.kind !== 'scheduled');
    if (f && (!m?.text || ts(f.last_at) > ts(m.at))) return { text: `✓ ${f.description || f.id}`, at: f.last_at };
    if (m?.text) return m;
    const sf = finished[0];
    return sf ? { text: `⏱ ${runLabel(sf.description || sf.id)}`, at: sf.last_at } : null;
  });

  const doing = $derived.by(() => {
    if (!host) return '';
    if (mode === 'offline') return host.last_seen ? `last seen ${clock(host.last_seen)}` : '';
    if (masterSched) return active.length ? 'scheduled job' : host.activity?.now || 'scheduled job';
    if (working) return host.activity?.now || 'working…';
    return lastDone ? `last: ${lastDone.text}` : '';
  });

  let open = $state(false);
  let lastHost: string | null = null;
  $effect(() => {
    if (lastHost !== store.current) open = false;
    lastHost = store.current;
  });
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && (open = false)} />

{#if host}
  <div class="relative shrink-0 px-3 md:px-6">
    {#if open}
      <div class="fixed inset-0 z-20" role="presentation" onclick={() => (open = false)}></div>
    {/if}
    <div class="relative mx-auto max-w-3xl">
      {#if open}
        <div
          class="scroll-thin absolute right-0 bottom-full left-0 z-30 mb-1 max-h-[50dvh] space-y-3 overflow-y-auto rounded-xl border border-line bg-raised p-3 shadow-lg"
        >
          <StatusCard bare />
          {#if all.length || finished.length}
            <div class="space-y-1">
              <div class="text-[10.5px] font-medium tracking-wide text-mute uppercase">Subagents</div>
              {#each active as a (a.id)}
                <button
                  class="flex w-full flex-col rounded-lg px-2 py-1 text-left hover:bg-line/40"
                  onclick={() => ((store.agent = a.id), (open = false))}
                >
                  <span class="flex w-full items-center gap-1.5 text-[11.5px]">
                    <Bot size={12} class="shrink-0 text-accent" />
                    <span class="truncate">{a.description || a.id}</span>
                    <span class="ml-auto shrink-0 font-mono text-[10px] text-mute tabular-nums">{elapsed(a.started_at, store.now)}</span>
                  </span>
                  {#if a.last_activity}<span class="w-full truncate pl-[18px] text-[10.5px] text-mute">{a.last_activity}</span>{/if}
                </button>
              {/each}
              {#each scheduled as a (a.id)}
                <button
                  class="flex w-full items-center gap-1.5 rounded-lg px-2 py-0.5 text-left text-[11px] text-mute/80 hover:bg-line/40 hover:text-ink"
                  onclick={() => ((store.agent = a.id), (open = false))}
                >
                  <Clock size={12} class="shrink-0" /><span class="truncate">{a.description || a.id}</span>
                  <span class="ml-auto shrink-0 font-mono text-[10px] tabular-nums">{elapsed(a.started_at, store.now)}</span>
                </button>
              {/each}
              {#each runs as g (g.key)}
                <button
                  class="flex w-full items-center gap-1.5 rounded-lg px-2 py-0.5 text-left text-[11px] hover:bg-line/40 hover:text-ink
                    {g.latest.kind === 'scheduled' ? 'text-mute/60' : 'text-mute'}"
                  onclick={() => ((store.agent = g.latest.id), (open = false))}
                >
                  {#if g.latest.kind === 'scheduled'}<Clock size={12} class="shrink-0" />{:else}<Check size={12} class="shrink-0" />{/if}
                  <span class="truncate">{g.label}</span>
                  <span class="ml-auto shrink-0 text-[10px]">{g.count > 1 ? `×${g.count} · ` : ''}{g.last_at ? clock(g.last_at) : ''}</span>
                </button>
              {/each}
            </div>
          {/if}
          <Processes />
          {#if host.activity?.last?.text}
            <div class="text-[10.5px] text-mute">
              Last activity{host.activity.last.at ? ` ${clock(host.activity.last.at)}` : ''}: {host.activity.last.text}
            </div>
          {/if}
        </div>
      {/if}

      <button
        class="flex h-6 w-full min-w-0 items-center gap-1.5 text-left text-[11px] whitespace-nowrap text-mute/90 hover:text-ink"
        onclick={() => (open = !open)}
        aria-expanded={open}
        title={doing}
      >
        <span class="size-1.5 shrink-0 rounded-full {dot} {mode === 'busy' ? 'animate-pulse' : 'opacity-70'}"></span>
        <span class="shrink-0 font-medium">{label}</span>
        {#if doing}
          <span class="flex min-w-0 items-center gap-1 {masterSched ? 'opacity-60' : ''}">
            · {#if masterSched}<Clock size={10} class="shrink-0" />{/if}<span class="truncate">{doing}</span>
          </span>
        {/if}
        {#if active.length}
          <span class="ml-auto flex max-w-[45%] min-w-0 shrink items-center gap-1 pl-2">
            <Bot size={11} class="shrink-0 text-accent/80" />
            <span class="shrink-0 tabular-nums">{active.length}</span>
            {#if latest?.last_activity}<span class="min-w-0 truncate">· {latest.last_activity}</span>{/if}
          </span>
        {:else if scheduled.length && schedOnly}
          <span class="ml-auto flex max-w-[40%] min-w-0 shrink items-center gap-1 pl-2 text-[10.5px] opacity-60" title="Scheduled background jobs">
            <Clock size={10} class="shrink-0" />
            <span class="truncate">{scheduled[0].description || scheduled[0].id}</span>
            {#if scheduled.length > 1}<span class="shrink-0">+{scheduled.length - 1}</span>{/if}
          </span>
        {/if}
        <ChevronUp
          size={12}
          class="shrink-0 transition-transform {active.length || (scheduled.length && schedOnly) ? '' : 'ml-auto'} {open ? 'rotate-180' : ''}"
        />
      </button>
    </div>
  </div>
{/if}
