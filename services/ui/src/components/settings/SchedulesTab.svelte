<script lang="ts">
  import { Bot, Clock, Gauge, Play } from '@lucide/svelte';
  import { JOB_EFFORTS, JOB_MODELS, jobSetting, jobWhen, resultWhen, type HostSettings, type JobEffort, type JobModel, type JobPatch } from '../../lib/hostinfo';
  import { summary } from '../../lib/jobschedule';
  import JobSchedule from './JobSchedule.svelte';
  import { runJob, setJob } from '../../lib/settings.svelte';
  import InfoHead from './InfoHead.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const sch = $derived(s.info.schedules);
  const settable = $derived(!!s.capabilities?.job_settings);
  const schedulable = $derived(!!s.capabilities?.job_schedule);
  let saving = $state<string | null>(null);

  async function save(job: string, patch: JobPatch) {
    saving = job;
    await setJob(s.host, job, patch);
    saving = null;
  }
  const TONE = { skipped: 'bg-line/60 text-mute', compacted: 'bg-idle/15 text-idle', failed: 'bg-busy/15 text-busy' };
</script>

<InfoHead name={s.host} title="Schedules" parts={['schedules']} at={sch?.at} hint="launchd jobs" />
{#if !sch}
  <Notice>No schedule data yet. Tap Refresh.</Notice>
{:else if !sch.jobs?.length}
  <Notice>No assistant launchd jobs installed.</Notice>
{:else}
  <div class="space-y-2">
    {#each sch.jobs as j (j.label)}
      <div class="rounded-lg border border-line bg-raised p-2.5">
        <div class="flex items-center gap-1.5">
          <Clock size={13} class="shrink-0 text-accent" />
          <span class="text-[12px] font-medium">{j.job}</span>
          <span class="min-w-0 flex-1 truncate text-[11px] text-mute">· {s.jobs?.[j.job]?.schedule ? summary(s.jobs[j.job].schedule!) : jobWhen(j)}</span>
          {#if j.runnable && j.loaded}
            <button
              class="flex shrink-0 items-center gap-1 rounded-md border border-line px-2 py-0.5 text-[11px] text-accent hover:bg-accent-soft"
              onclick={() => runJob(s.host, j.job)}
            ><Play size={11} /> Run now</button>
          {/if}
        </div>
        {#if j.prompt}<div class="mt-1 truncate font-mono text-[10.5px] text-mute">{j.prompt}</div>{/if}
        {#if j.runnable && schedulable}
          <JobSchedule job={j.job} saved={s.jobs?.[j.job]?.schedule} busy={saving === j.job}
            onsave={(schedule) => save(j.job, { schedule })} />
        {/if}
        {#if j.runnable && settable}
          {@const cur = jobSetting(s.jobs, j.job)}
          <div class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[10.5px] text-mute">
            <label class="flex min-w-0 flex-1 items-center gap-1.5">
              <Bot size={12} class="shrink-0" /> Model
              <select aria-label="{j.job} model" disabled={saving === j.job}
                class="min-w-0 flex-1 rounded-md border border-line bg-panel px-1.5 py-1 text-[11px] text-ink"
                value={cur.model}
                onchange={(e) => save(j.job, { model: e.currentTarget.value as JobModel })}>
                {#each JOB_MODELS as m (m.id)}<option value={m.id}>{m.label}</option>{/each}
              </select>
            </label>
            <label class="flex min-w-0 flex-1 items-center gap-1.5">
              <Gauge size={12} class="shrink-0" /> Effort
              <select aria-label="{j.job} effort" disabled={saving === j.job}
                class="min-w-0 flex-1 rounded-md border border-line bg-panel px-1.5 py-1 text-[11px] text-ink"
                value={cur.effort}
                onchange={(e) => save(j.job, { effort: e.currentTarget.value as JobEffort })}>
                {#each JOB_EFFORTS as l (l.id)}<option value={l.id}>{l.label}</option>{/each}
              </select>
            </label>
          </div>
        {/if}
        <div class="mt-1.5 flex flex-wrap gap-1 text-[10px]">
          <span class="rounded px-1.5 py-px {j.loaded ? 'bg-idle/15 text-idle' : 'bg-danger/10 text-danger'}">{j.loaded ? 'loaded' : 'not loaded'}</span>
          {#if j.state}<span class="rounded bg-line/60 px-1.5 py-px text-mute">{j.state}</span>{/if}
          {#if j.runs != null}<span class="rounded bg-line/60 px-1.5 py-px text-mute">{j.runs} {j.last_result ? 'checks' : 'runs'}</span>{/if}
          {#if j.last_exit}<span class="rounded px-1.5 py-px {j.last_exit === '0' || j.last_exit.startsWith('(') ? 'bg-line/60 text-mute' : 'bg-busy/15 text-busy'}">last exit {j.last_exit}</span>{/if}
        </div>
        {#if j.last_result}
          {@const r = j.last_result}
          <div class="mt-1 flex flex-wrap gap-1 text-[10px]">
            <span class="rounded px-1.5 py-px {TONE[r.status] ?? TONE.skipped}" title={r.at}>{r.status} {resultWhen(r.at)}: {r.reason}</span>
            {#if j.last_acted && r.status === 'skipped'}
              <span class="rounded px-1.5 py-px {TONE[j.last_acted.status] ?? TONE.skipped}" title={j.last_acted.at}>last {j.last_acted.status} {resultWhen(j.last_acted.at)}: {j.last_acted.reason}</span>
            {/if}
          </div>
        {/if}
      </div>
    {/each}
  </div>
  <div class="mt-2 text-[10.5px] text-mute">
    Only brief, check-in and mail-watch can be started and scheduled from here.
    {#if schedulable}A new schedule is written into the job's launchd plist on the host; Reset brings back the installed one.
    {:else}Update the node to change when a job runs.{/if}
    {#if settable}The model and effort of a job apply to the subagent it starts; Default keeps the Subagents setting.
    {:else}Update the node to set a model and effort per job.{/if}
  </div>
{/if}
