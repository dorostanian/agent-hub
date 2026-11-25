<script lang="ts">
  import { AlarmClock, ChevronDown, Clock, LoaderCircle, RefreshCw } from '@lucide/svelte';
  import { jobWhen } from '../lib/hostinfo';
  import { nextRun, summary, whenText } from '../lib/jobschedule';
  import { loadHost, panel, refresh } from '../lib/settings.svelte';
  import { store } from '../lib/store.svelte';
  import { untrack } from 'svelte';

  // read-only list of the assistant's launchd jobs and waiting hub-later prompts, in the right
  // panel; folded by default, loads and refreshes the schedules section when opened
  let { host }: { host: string } = $props();
  let open = $state(false);
  const s = $derived(panel.hosts[host]);
  const sch = $derived(s?.info.schedules);
  const busy = $derived((panel.refreshing[host] ?? []).includes('schedules'));
  const now = $derived(new Date(store.now));
  const count = $derived((sch?.jobs?.length ?? 0) + (sch?.later?.length ?? 0));

  async function load() {
    if (!panel.hosts[host]) await loadHost(host);
    refresh(host, ['schedules']);
  }
  $effect(() => {
    void host;
    if (open) untrack(load);
  });
</script>

<div class="border-b border-line" data-checklist-section="jobs">
  <div class="flex items-center gap-1 px-2 py-1.5">
    <button class="flex min-w-0 flex-1 items-center gap-1.5 px-1 text-[11.5px] text-mute hover:text-ink" onclick={() => (open = !open)} aria-expanded={open}>
      <ChevronDown size={12} class="shrink-0 transition-transform {open ? '' : '-rotate-90'}" />
      <Clock size={12} strokeWidth={1.75} class="shrink-0 text-accent/70" />
      <span class="font-medium">Scheduled jobs</span>
      {#if sch}<span class="text-mute/70">· {count}</span>{/if}
    </button>
    {#if open}
      <button class="rounded p-0.5 text-mute/60 hover:text-accent" onclick={load} disabled={busy} title="Refresh" aria-label="Refresh scheduled jobs">
        {#if busy}<LoaderCircle size={12} class="animate-spin" />{:else}<RefreshCw size={12} strokeWidth={1.75} />{/if}
      </button>
    {/if}
  </div>
  {#if open}
    <div class="scroll-thin max-h-[40vh] overflow-y-auto px-2 pb-2" data-jobs>
      {#if !sch}
        <p class="px-1.5 py-1 text-[11px] text-mute">{busy ? 'Loading…' : 'No schedule data yet.'}</p>
      {:else if !count}
        <p class="px-1.5 py-1 text-[11px] text-mute">No scheduled jobs.</p>
      {:else}
        <ul class="space-y-1">
          {#each sch.jobs ?? [] as j (j.label)}
            {@const next = j.loaded ? nextRun(j.times, now) : null}
            {@const failed = !!j.last_exit && j.last_exit !== '0' && !j.last_exit.startsWith('(')}
            <li class="rounded-md bg-raised/60 px-2 py-1" data-job={j.job}>
              <div class="flex items-center gap-1.5">
                <span class="size-1.5 shrink-0 rounded-full {!j.loaded ? 'bg-danger/60' : failed ? 'bg-busy/70' : 'bg-idle/70'}" title={j.loaded ? 'loaded' : 'not loaded'}></span>
                <span class="min-w-0 flex-1 truncate text-[11.5px] font-medium">{j.job}</span>
                {#if next}<span class="shrink-0 text-[10.5px] text-accent/80" title="Next run">next {whenText(next, now)}</span>{/if}
              </div>
              <div class="mt-0.5 truncate pl-3 text-[10.5px] text-mute">{s?.jobs?.[j.job]?.schedule ? summary(s.jobs[j.job].schedule!) : jobWhen(j)}</div>
              <div class="flex flex-wrap gap-x-2 pl-3 text-[10px] text-mute/80">
                {#if !j.loaded}<span class="text-danger/80">not loaded</span>{/if}
                {#if j.runs != null}<span>{j.runs} runs</span>{/if}
                {#if j.last_exit}<span class={failed ? 'text-busy' : ''}>last exit {j.last_exit}</span>{/if}
                {#if j.last_result}<span>last {j.last_result.status} {j.last_result.at.slice(5, 16)}</span>{/if}
              </div>
            </li>
          {/each}
          {#each sch.later ?? [] as l (l.id)}
            <li class="rounded-md bg-raised/60 px-2 py-1" data-later={l.id}>
              <div class="flex items-center gap-1.5">
                <AlarmClock size={11} strokeWidth={1.75} class="shrink-0 text-mute/70" />
                <span class="shrink-0 font-mono text-[10.5px] text-mute">{l.id}</span>
                <span class="min-w-0 flex-1"></span>
                <span class="shrink-0 text-[10.5px] text-accent/80">{whenText(new Date(l.at), now)}</span>
              </div>
              <div class="line-clamp-3 pl-4 text-[11px] leading-snug break-words" title={l.prompt}>{l.prompt}</div>
            </li>
          {/each}
        </ul>
        {#if sch.later == null}
          <p class="mt-1 px-1.5 text-[10px] text-mute/70">hub-later prompts show after a node update.</p>
        {/if}
      {/if}
    </div>
  {/if}
</div>
