<script lang="ts">
  import { Bot, ChevronDown, Gauge, Pin, Target } from '@lucide/svelte';
  import { hostState } from '../lib/effort';
  import { inFlight, markWorkingOnStale, workingOnStale } from '../lib/status';
  import { currentHost, refOpts, store } from '../lib/store.svelte';
  import { clock, enhance } from '../lib/util';
  import { dayRow, usageLine, usageRows, usageStale, usageTitle } from '../lib/usage';

  // Working on / Done today; "Waiting on you" items live in the Needs you popup
  let { bare = false }: { bare?: boolean } = $props();
  const host = $derived(currentHost());
  let open = $state(true);
  // idle for a while: grey the "Working on" line instead of trusting it
  const html = $derived(
    host && workingOnStale(host, hostState(host), store.now) ? markWorkingOnStale(host.status_html) : host?.status_html,
  );
  // subagents at work: the goal and their tasks instead of the pin, which may be older (#w5196)
  const flight = $derived(host ? inFlight(host) : null);
  // plan usage of this assistant, greyed once the status line has not reported for 15 min
  const plan = $derived(host?.system?.usage);
  const planRows = $derived(usageRows(plan, store.now));
</script>

{#if host && (host.status_html || flight)}
  <div class={bare ? '' : 'mx-auto w-full max-w-3xl px-3 pt-3 md:px-6'}>
    <div class={bare ? '' : 'rounded-xl border border-line bg-raised/80 shadow-[0_1px_2px_rgba(0,0,0,0.03)]'}>
      <button class="flex w-full items-center gap-2 px-3.5 py-2 text-left" onclick={() => (open = !open)}>
        <Pin size={12} class="text-accent" />
        <span class="text-[11px] font-medium tracking-wide text-mute uppercase">Status</span>
        {#if host.status_at && (!flight || flight.goal.length)}<span class="text-[10.5px] text-mute/70">{clock(host.status_at)}</span>{/if}
        <ChevronDown size={13} class="ml-auto text-mute transition-transform {open ? 'rotate-180' : ''}" />
      </button>
      {#if open}
        <div class="max-h-[38vh] overflow-y-auto px-3.5 pb-3 text-[12.5px]">
          {#if flight}
            <div class="space-y-1.5" data-in-flight={flight.count}>
              {#if flight.goal.length}
                <div class="flex items-start gap-1.5" title="Goal (Working on)">
                  <Target size={12} class="mt-[3px] shrink-0 text-accent/80" />
                  <span class="min-w-0">{flight.goal.join(' · ')}</span>
                </div>
              {/if}
              <div class="flex items-start gap-1.5 text-mute" title={`${flight.count} running`}>
                <span class="mt-px flex shrink-0 items-center gap-0.5 tabular-nums">{flight.count}<Bot size={12} class="text-accent/80" /></span>
                <span class="min-w-0">{flight.tasks.join(' · ')}</span>
              </div>
            </div>
          {:else}
            <div class="rich" use:enhance={refOpts(host.name)}>{@html html}</div>
          {/if}
          {#if plan && planRows.length}
            <div
              class="mt-2 flex items-center gap-1.5 border-t border-line/60 pt-2 text-[11px] tabular-nums {usageStale(plan, store.now) ? 'text-mute/60' : 'text-mute'}"
              title={usageTitle(plan, planRows, store.now)}
            >
              <Gauge size={11} class="shrink-0" />
              <span>{usageLine(planRows, dayRow(plan, store.now))}</span>
            </div>
          {/if}
        </div>
      {/if}
    </div>
  </div>
{/if}
