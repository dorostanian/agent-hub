<script lang="ts">
  // one slim line above the composer: Working on, Done today and the master's last activity sit
  // in the checklist panel, subagents and processes in the header strip; a worker's name jumps
  // to the request it reports on
  import { Bot, Check, Clock, Hourglass } from '@lucide/svelte';
  import EffortIcon from './EffortIcon.svelte';
  import { hostState, levelTone, shortModel } from '../lib/effort';
  import { hostLine, stateDot, workAgents } from '../lib/status';
  import { currentHost, jumpToMessage, store, toast } from '../lib/store.svelte';
  import { workerRequest } from '../lib/worker';
  import { clock, ts } from '../lib/util';

  const host = $derived(currentHost());
  const all = $derived(host?.agents?.active ?? []);
  const active = $derived(host ? workAgents(host) : []);
  const scheduled = $derived(all.filter((a) => a.kind === 'scheduled'));
  const mode = $derived(host ? hostState(host) : 'unknown');
  const label = $derived(
    { busy: 'Busy', working: 'Working', waiting: 'Waiting', idle: 'Idle', compacting: 'Compacting', offline: 'Offline' }[mode] ?? 'Unknown',
  );
  const dot = $derived(stateDot(mode));
  // the same line as the sidebar and the chat header pill
  const line = $derived(host ? hostLine(host, mode, store.now) : null);
  const latest = $derived([...active].sort((a, b) => ts(b.last_at) - ts(a.last_at))[0]);
  const working = $derived(mode === 'busy' || mode === 'compacting');
  // a tap on a worker goes to the request it reports on (its newest hub-progress row)
  const lastAgent = $derived(active.filter((a) => a.description).at(-1));
  function goTo(a: { description: string } | undefined) {
    if (!host || !a) return;
    const id = workerRequest(store.messages[host.name] ?? [], a.description);
    if (id) jumpToMessage(host.name, id);
    else toast(`${a.description}: no progress line yet`);
  }
  const masterSched = $derived(working && host?.activity?.kind === 'scheduled');
  // scheduled jobs only surface when no real work is running
  const schedOnly = $derived(!active.length && (!working || masterSched));

  // the main session's model and effort: what it actually runs, else the Settings values
  const run = $derived.by(() => {
    if (!host || !working) return null;
    const settingsModel = host.effort?.claude?.main;
    const actual = { model: host.main_run?.model, effort: host.main_run?.effort };
    const model = actual.model || (settingsModel && settingsModel !== 'default' ? settingsModel : null);
    const effort = actual.effort || host.effort?.main || null;
    if (!model && !effort) return null;
    const fromSettings = !actual.model || !actual.effort;
    return { model: shortModel(model), effort, fromSettings };
  });

  const doing = $derived.by(() => {
    if (!host) return '';
    if (mode === 'offline') return host.last_seen ? `last seen ${clock(host.last_seen)}` : '';
    return line && line.kind !== 'state' ? line.text : '';
  });
</script>

{#if host}
  <div class="relative shrink-0 px-3 md:px-6">
    <div class="relative mx-auto max-w-3xl">
      <div
        class="flex h-6 w-full min-w-0 items-center gap-1.5 text-left text-[11px] whitespace-nowrap text-mute/90"
        data-status-line
        title={line?.agents ? `${line.agents} running · ${doing}` : doing}
      >
        <span class="size-1.5 shrink-0 rounded-full {dot} {mode === 'busy' ? 'animate-pulse' : 'opacity-70'}"></span>
        <span class="shrink-0 font-medium">{label}</span>
        {#if run}
          <span
            class="flex shrink-0 items-center gap-0.5 rounded-full border border-mute/20 px-1.5 text-[10px] leading-4 {run.fromSettings ? 'opacity-60' : ''}"
            data-main-run
            title={run.fromSettings ? 'Main session (from Settings, not confirmed running)' : 'Main session model and effort'}
          >
            {#if run.model}<span>{run.model}</span>{/if}
            {#if run.model && run.effort}<span class="opacity-60">·</span>{/if}
            {#if run.effort}<span class="inline-flex items-center gap-0.5 {levelTone(run.effort)}"><EffortIcon level={run.effort} size={9} />{run.effort}</span>{/if}
            {#if run.fromSettings}<span class="opacity-70">*</span>{/if}
          </span>
        {/if}
        {#if doing || line?.agents}
          <span class="flex min-w-0 items-center gap-1 {line?.sched ? 'opacity-60' : ''}">
            ·
            {#if line?.agents}<span class="flex shrink-0 items-center gap-0.5 tabular-nums" data-agents={line.agents}>{line.agents}<Bot size={11} class="text-accent/80" /></span>{:else if line?.sched}<Clock size={10} class="shrink-0" />{:else if line?.kind === 'waiting'}<Hourglass size={10} class="shrink-0" />{:else if line?.kind === 'done'}<Check size={10} class="shrink-0" />{/if}
            {#if line?.agents && lastAgent}<button class="truncate hover:underline" title="Go to its request" onclick={() => goTo(lastAgent)}>{doing}</button>{:else}<span class="truncate">{doing}</span>{/if}
            {#if line?.more}<span class="shrink-0 opacity-70">+{line.more}</span>{/if}
          </span>
        {/if}
        {#if active.length}
          <span class="ml-auto flex max-w-[45%] min-w-0 shrink items-center gap-1 pl-2">
            <Bot size={11} class="shrink-0 text-accent/80" />
            <span class="shrink-0 tabular-nums">{active.length}</span>
            {#if latest?.last_activity}<button class="min-w-0 truncate hover:underline" title="{latest.description}: go to its request" onclick={() => goTo(latest)}>· {latest.last_activity}</button>{/if}
          </span>
        {:else if scheduled.length && schedOnly}
          <span class="ml-auto flex max-w-[40%] min-w-0 shrink items-center gap-1 pl-2 text-[10.5px] opacity-60" title="Scheduled background jobs">
            <Clock size={10} class="shrink-0" />
            <span class="truncate">{scheduled[0].description || scheduled[0].id}</span>
            {#if scheduled.length > 1}<span class="shrink-0">+{scheduled.length - 1}</span>{/if}
          </span>
        {/if}
      </div>
    </div>
  </div>
{/if}
