<script lang="ts">
  import { Check, CircleStop, SquareTerminal } from '@lucide/svelte';
  import { processCounts } from '../lib/effort';
  import { control, currentHost, store } from '../lib/store.svelte';
  import type { Process } from '../lib/types';
  import { clock, elapsed } from '../lib/util';

  // Background shells of the session (dev servers, tunnels, watchers), apart from the work
  let { label = true }: { label?: boolean } = $props();
  const host = $derived(currentHost());
  const all = $derived(host?.agents?.processes ?? []);
  const running = $derived(all.filter((p) => p.running));
  const ended = $derived(all.filter((p) => !p.running));
  const counts = $derived(host ? processCounts(host) : { named: 0, other: 0, total: 0 });
  let stopping = $state<string[]>([]);

  function stop(p: Process) {
    if (!confirm(`Stop process "${p.description || p.id}"?`)) return;
    stopping = [...stopping, p.id];
    control('stop_process', { process_id: p.id });
    // show Stop again if it is still running a minute later
    setTimeout(() => (stopping = stopping.filter((id) => id !== p.id)), 60_000);
  }
</script>

{#if counts.total || ended.length}
  <div class="space-y-1">
    {#if label}
      <div class="text-[10.5px] font-medium tracking-wide text-mute uppercase">Processes</div>
    {/if}
    {#each running as p (p.id)}
      <div class="flex w-full items-center gap-1.5 rounded-lg px-2 py-0.5 text-[11px] text-mute hover:bg-line/40" title={p.command}>
        <SquareTerminal size={12} class="shrink-0" />
        <span class="truncate text-ink/80">{p.description || p.id}</span>
        <span class="ml-auto shrink-0 font-mono text-[10px] tabular-nums">{elapsed(p.started_at, store.now)}</span>
        {#if stopping.includes(p.id)}
          <span class="shrink-0 text-[10px] text-mute/70">stopping…</span>
        {:else}
          <button
            class="shrink-0 rounded-md p-0.5 text-mute/70 hover:bg-danger/10 hover:text-danger"
            title="Stop"
            aria-label={`Stop ${p.description || p.id}`}
            onclick={() => stop(p)}
          >
            <CircleStop size={13} />
          </button>
        {/if}
      </div>
    {/each}
    {#if counts.other}
      <div class="flex items-center gap-1.5 px-2 py-0.5 text-[11px] text-mute/70" title="Counted by the CLI but not named in the transcript">
        <SquareTerminal size={12} class="shrink-0 opacity-60" />
        {counts.other} other {counts.other === 1 ? 'shell' : 'shells'}
      </div>
    {/if}
    {#each ended as p (p.id)}
      <div class="flex w-full items-center gap-1.5 px-2 py-0.5 text-[11px] text-mute/60" title={p.command}>
        <Check size={12} class="shrink-0" />
        <span class="truncate">{p.description || p.id}</span>
        <span class="ml-auto shrink-0 text-[10px]">{p.status ?? 'ended'}{p.ended_at ? ` ${clock(p.ended_at)}` : ''}</span>
      </div>
    {/each}
  </div>
{/if}
