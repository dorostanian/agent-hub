<script lang="ts">
  import { AlarmClock, Check, ChevronDown, Clock, Lock, LoaderCircle, Pencil, Play, RefreshCw, Trash2, X } from '@lucide/svelte';
  import JobSchedule from './settings/JobSchedule.svelte';
  import { jobWhen } from '../lib/hostinfo';
  import { nextRun, summary, whenText } from '../lib/jobschedule';
  import { laterAction, loadHost, panel, refresh, runJob, setJob } from '../lib/settings.svelte';
  import { store } from '../lib/store.svelte';
  import { untrack } from 'svelte';

  // the assistant's launchd jobs and waiting hub-later prompts, in the right panel; folded by
  // default, loads and refreshes the schedules section when opened. Jobs: run now and edit the
  // schedule (built-in, never deleted); hub-later prompts: edit time and prompt, run now, delete
  let { host, startOpen = false }: { host: string; startOpen?: boolean } = $props();
  let open = $state(untrack(() => startOpen));
  const s = $derived(panel.hosts[host]);
  const sch = $derived(s?.info.schedules);
  const busy = $derived((panel.refreshing[host] ?? []).includes('schedules'));
  const now = $derived(new Date(store.now));
  const count = $derived((sch?.jobs?.length ?? 0) + (sch?.later?.length ?? 0));

  // one row in edit mode at a time: a job label or a hub-later id
  let editing = $state<string | null>(null);
  let saving = $state(false);
  let when = $state('');
  let prompt = $state('');
  const schedulable = $derived(!!s?.capabilities?.job_schedule);
  const laterable = $derived(!!s?.capabilities?.later);

  function editLater(l: { id: string; at: string; prompt: string }) {
    editing = editing === l.id ? null : l.id;
    when = l.at.slice(0, 10) + ' ' + l.at.slice(11, 16);
    prompt = l.prompt;
  }
  async function saveLater(l: { id: string; at: string; prompt: string }) {
    const patch: { when?: string; prompt?: string } = {};
    if (when.trim() !== l.at.slice(0, 10) + ' ' + l.at.slice(11, 16)) patch.when = when.trim();
    if (prompt.trim() && prompt.trim() !== l.prompt) patch.prompt = prompt.trim();
    if (patch.when || patch.prompt) await laterAction(host, l.id, 'edit', patch);
    editing = null;
  }
  async function saveJob(job: string, schedule: Parameters<typeof setJob>[2]['schedule']) {
    saving = true;
    await setJob(host, job, { schedule });
    saving = false;
  }
  const btn = 'shrink-0 rounded p-0.5 text-mute/60 hover:text-accent disabled:opacity-40';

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
                {#if j.runnable && schedulable}
                  <button class={btn} onclick={() => (editing = editing === j.label ? null : j.label)} title="Edit schedule" aria-label="Edit {j.job}" data-job-edit><Pencil size={11} strokeWidth={1.75} /></button>
                {/if}
                {#if j.runnable}
                  <button class={btn} disabled={!j.loaded} onclick={() => runJob(host, j.job)} title="Run now, once (schedule stays)" aria-label="Run {j.job} now" data-job-run><Play size={11} strokeWidth={1.75} /></button>
                {/if}
                <span class="shrink-0 p-0.5 text-mute/40" title="Built-in job: cannot be deleted{j.runnable ? '' : ', runs on its own'}" data-job-builtin><Lock size={10} strokeWidth={1.75} /></span>
              </div>
              <div class="mt-0.5 truncate pl-3 text-[10.5px] text-mute">{s?.jobs?.[j.job]?.schedule ? summary(s.jobs[j.job].schedule!) : jobWhen(j)}</div>
              <div class="flex flex-wrap gap-x-2 pl-3 text-[10px] text-mute/80">
                {#if !j.loaded}<span class="text-danger/80">not loaded</span>{/if}
                {#if j.runs != null}<span>{j.runs} runs</span>{/if}
                {#if j.last_exit}<span class={failed ? 'text-busy' : ''}>last exit {j.last_exit}</span>{/if}
                {#if j.last_result}<span>last {j.last_result.status} {j.last_result.at.slice(5, 16)}</span>{/if}
              </div>
              {#if editing === j.label}
                <div class="pl-3" data-job-editor>
                  <JobSchedule job={j.job} saved={s?.jobs?.[j.job]?.schedule} busy={saving} onsave={(sc) => saveJob(j.job, sc)} />
                </div>
              {/if}
            </li>
          {/each}
          {#each sch.later ?? [] as l (l.id)}
            <li class="rounded-md bg-raised/60 px-2 py-1" data-later={l.id}>
              <div class="flex items-center gap-1.5">
                <AlarmClock size={11} strokeWidth={1.75} class="shrink-0 text-mute/70" />
                <span class="shrink-0 font-mono text-[10.5px] text-mute">{l.id}</span>
                <span class="min-w-0 flex-1"></span>
                <span class="shrink-0 text-[10.5px] text-accent/80">{whenText(new Date(l.at), now)}</span>
                {#if laterable}
                  <button class={btn} onclick={() => editLater(l)} title="Edit time and prompt" aria-label="Edit {l.id}" data-later-edit><Pencil size={11} strokeWidth={1.75} /></button>
                  <button class={btn} onclick={() => laterAction(host, l.id, 'run')} title="Run now, once (still runs at its time)" aria-label="Run {l.id} now" data-later-run><Play size={11} strokeWidth={1.75} /></button>
                  <button class="{btn} hover:!text-danger" onclick={() => laterAction(host, l.id, 'delete')} title="Delete" aria-label="Delete {l.id}" data-later-delete><Trash2 size={11} strokeWidth={1.75} /></button>
                {/if}
              </div>
              {#if editing === l.id}
                <form class="mt-1 space-y-1 pl-4 text-[11px]" data-later-editor onsubmit={(e) => { e.preventDefault(); saveLater(l); }}>
                  <input class="w-full rounded-md border border-line bg-panel px-1.5 py-1 text-[11px]" bind:value={when}
                    placeholder="HH:MM, YYYY-MM-DD HH:MM or +30m" aria-label="When" />
                  <textarea class="w-full rounded-md border border-line bg-panel px-1.5 py-1 text-[11px] leading-snug" rows="3" bind:value={prompt} aria-label="Prompt"></textarea>
                  <div class="flex gap-1">
                    <button type="submit" class="flex items-center gap-1 rounded-md bg-accent-soft px-1.5 py-0.5 text-accent hover:bg-accent/20"><Check size={11} /> Save</button>
                    <button type="button" class="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-mute hover:bg-line/40" onclick={() => (editing = null)}><X size={11} /> Cancel</button>
                  </div>
                </form>
              {:else}
                <div class="line-clamp-3 pl-4 text-[11px] leading-snug break-words" title={l.prompt}>{l.prompt}</div>
              {/if}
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
