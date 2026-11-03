<script lang="ts">
  import { CalendarClock, Check, Plus, RotateCcw, X } from '@lucide/svelte';
  import {
    DAY_NAMES, MAX_EVERY, MIN_EVERY, PRESETS, WEEK, WEEKDAYS,
    fromPreset, presetOf, problem, sameSchedule, summary, tidy, type PresetId, type Schedule,
  } from '../../lib/jobschedule';

  let { job, saved, busy, onsave }: {
    job: string;
    /** the schedule set from the app, if any; otherwise the installed one runs */
    saved: Schedule | undefined;
    busy: boolean;
    onsave: (s: Schedule | 'default') => void;
  } = $props();

  let draft = $state<Schedule | null>(null);
  let seen: Schedule | undefined;
  // follow the saved schedule (also after a save), keep the edit in progress otherwise
  $effect(() => {
    if (!sameSchedule(saved, seen)) {
      seen = saved;
      draft = saved ? structuredClone($state.snapshot(saved)) : null;
    }
  });

  const preset = $derived(draft ? presetOf(draft) : null);
  const bad = $derived(draft ? problem(draft) : null);
  const dirty = $derived(draft ? !sameSchedule(tidy(draft), saved) : false);
  const days = $derived(draft && !('off' in draft) ? (draft.days ?? []) : []);

  function pick(id: PresetId) {
    draft = fromPreset(id, draft);
  }
  function toggleDay(d: number) {
    if (!draft || 'off' in draft) return;
    const all = days.length ? days : WEEK;
    const next = all.includes(d) ? all.filter((x) => x !== d) : [...all, d];
    draft = { ...draft, days: next.length === 7 ? undefined : next };
  }
  function setDays(next: number[] | undefined) {
    if (draft && !('off' in draft)) draft = { ...draft, days: next };
  }
  function setTime(i: number, v: string) {
    if (draft && 'at' in draft) draft = { ...draft, at: draft.at.map((t, k) => (k === i ? v : t)) };
  }
  function addTime() {
    if (draft && 'at' in draft) draft = { ...draft, at: [...draft.at, '12:00'] };
  }
  function dropTime(i: number) {
    if (draft && 'at' in draft && draft.at.length > 1) draft = { ...draft, at: draft.at.filter((_, k) => k !== i) };
  }
  const chip = (on: boolean) =>
    `rounded-md border px-2 py-0.5 text-[11px] ${on ? 'border-accent bg-accent-soft text-accent' : 'border-line text-mute hover:bg-line/40'}`;
  const field = 'rounded-md border border-line bg-panel px-1.5 py-1 text-[11px] text-ink';
</script>

<div class="mt-1.5 rounded-md border border-line/70 bg-panel/50 p-2 text-[10.5px] text-mute" aria-label="{job} schedule">
  <div class="flex items-center gap-1.5">
    <CalendarClock size={12} class="shrink-0" /> Schedule
    <span class="min-w-0 flex-1 truncate text-ink">{draft ? summary(tidy(draft)) : 'installed schedule'}</span>
    {#if saved}
      <button class="flex items-center gap-1 rounded-md px-1.5 py-0.5 hover:bg-line/40 disabled:opacity-50" disabled={busy}
        title="Back to the installed schedule" onclick={() => onsave('default')}><RotateCcw size={11} /> Reset</button>
    {/if}
  </div>
  <div class="mt-1.5 flex flex-wrap gap-1" role="group" aria-label="{job} how often">
    {#each PRESETS as p (p.id)}
      <button class={chip(preset === p.id)} aria-pressed={preset === p.id} onclick={() => pick(p.id)}>{p.label}</button>
    {/each}
  </div>
  {#if draft && 'every' in draft}
    <div class="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
      {#if preset === 'custom'}
        <label class="flex items-center gap-1">Every
          <input type="number" min={MIN_EVERY} max={MAX_EVERY} step="5" class="{field} w-16" aria-label="{job} minutes"
            bind:value={draft.every} /> min</label>
      {/if}
      <label class="flex items-center gap-1">From
        <input type="time" class={field} aria-label="{job} from" bind:value={draft.from} /></label>
      <label class="flex items-center gap-1">to
        <input type="time" class={field} aria-label="{job} to" bind:value={draft.to} /></label>
    </div>
  {:else if draft && 'at' in draft}
    <div class="mt-1.5 flex flex-wrap items-center gap-1.5">
      <span>At</span>
      {#each draft.at as t, i (i)}
        <span class="flex items-center gap-0.5">
          <input type="time" class={field} aria-label="{job} time {i + 1}" value={t}
            onchange={(e) => setTime(i, e.currentTarget.value)} />
          {#if draft.at.length > 1}
            <button class="rounded p-0.5 hover:bg-line/40" aria-label="Remove time" onclick={() => dropTime(i)}><X size={11} /></button>
          {/if}
        </span>
      {/each}
      {#if draft.at.length < 24}
        <button class="flex items-center gap-0.5 rounded-md border border-line px-1.5 py-0.5 hover:bg-line/40" onclick={addTime}><Plus size={11} /> Time</button>
      {/if}
    </div>
  {/if}
  {#if draft && !('off' in draft)}
    <div class="mt-1.5 flex flex-wrap items-center gap-1" role="group" aria-label="{job} days">
      <button class={chip(!days.length)} aria-pressed={!days.length} onclick={() => setDays(undefined)}>Every day</button>
      <button class={chip(days.length === 5 && WEEKDAYS.every((d) => days.includes(d)))} onclick={() => setDays([...WEEKDAYS])}>Weekdays</button>
      <span class="mx-0.5 text-line">|</span>
      {#each WEEK as d (d)}
        <button class={chip(days.includes(d))} aria-pressed={days.includes(d)} onclick={() => toggleDay(d)}>{DAY_NAMES[d]}</button>
      {/each}
    </div>
  {/if}
  {#if draft && (dirty || bad)}
    <div class="mt-1.5 flex items-center gap-2">
      <button class="flex items-center gap-1 rounded-md border border-accent bg-accent-soft px-2 py-0.5 text-[11px] text-accent disabled:opacity-50"
        disabled={busy || !!bad || !dirty} onclick={() => draft && onsave(tidy(draft))}><Check size={11} /> Save schedule</button>
      <button class="rounded-md px-1.5 py-0.5 hover:bg-line/40" onclick={() => (draft = saved ? structuredClone($state.snapshot(saved)) : null)}>Cancel</button>
      {#if bad}<span class="text-busy">{bad}</span>{/if}
    </div>
  {/if}
</div>
