<script lang="ts">
  import { untrack } from 'svelte';
  import { LoaderCircle, Merge, Sparkles, Tag } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { mergeGroup, mergeThread } from '../lib/store.svelte';
  import { groupNote, groupPlan, mergeNote, mergeTargets } from '../lib/threads';
  import type { Thread } from '../lib/types';

  // opened fresh each time, so `start` only sets the first pick
  let { host, threads, start, onclose }: { host: string; threads: Thread[]; start: number; onclose: () => void } = $props();
  let from = $state<number[]>(untrack(() => [start]));
  let into = $state<number | null>(null);
  let busy = $state(false);
  const sources = $derived(threads.filter((t) => from.includes(t.id)));
  const targets = $derived(mergeTargets(threads, from));
  const target = $derived(targets.find((t) => t.id === into));

  // Similar: the hub's groups of threads on one topic, each with an editable name and its own picks
  type Suggestion = { name: string; terms: string[]; ids: number[]; picked: number[] };
  let similar = $state(false);
  let suggestions = $state<Suggestion[] | null>(null);
  let failed = $state('');

  async function findSimilar() {
    similar = true;
    if (suggestions) return;
    try {
      suggestions = (await api.similarThreads(host)).map((g) => ({ name: g.title, terms: g.terms, ids: g.ids, picked: [...g.ids] }));
    } catch (e) {
      failed = String(e);
      suggestions = [];
    }
  }

  const planOf = (g: Suggestion) => groupPlan(threads.filter((t) => g.ids.includes(t.id) && g.picked.includes(t.id)), g.name, threads);

  async function apply(g: Suggestion) {
    const plan = planOf(g);
    if (!plan.ok || busy) return;
    busy = true;
    const ok = await mergeGroup(host, g.name, plan.sources);
    busy = false;
    if (!ok) return;
    suggestions = (suggestions ?? []).filter((x) => x !== g);
    if (!suggestions.length) onclose();
  }

  async function submit() {
    if (!sources.length || !target || busy) return;
    busy = true;
    for (const s of sources) await mergeThread(host, s, target);
    onclose();
  }

  function onKey(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    onclose();
  }
</script>

<svelte:window onkeydown={onKey} />

<div
  class="fixed inset-0 z-50 flex items-center justify-center bg-black/25 p-4"
  role="presentation"
  onclick={(e) => e.target === e.currentTarget && onclose()}
>
  <div
    class="w-full {similar ? 'max-w-md' : 'max-w-sm'} rounded-2xl border border-line bg-raised p-4 shadow-2xl"
    role="dialog"
    aria-modal="true"
    aria-labelledby="merge-title"
  >
    <div class="mb-3 flex items-center gap-2">
      <h2 id="merge-title" class="flex items-center gap-1.5 text-[13px] font-semibold">
        <Merge size={14} class="text-accent" /> Merge threads
      </h2>
      {#if threads.length > 1}
        <div class="ml-auto flex rounded-lg border border-line p-0.5 text-[11px]" role="group" aria-label="How to pick">
          <button
            class="rounded-md px-2 py-0.5 transition-colors {similar ? 'text-mute hover:text-ink' : 'bg-accent-soft text-ink'}"
            aria-pressed={!similar}
            onclick={() => (similar = false)}
          >Pick</button>
          <button
            class="flex items-center gap-1 rounded-md px-2 py-0.5 transition-colors {similar ? 'bg-accent-soft text-ink' : 'text-mute hover:text-ink'}"
            aria-pressed={similar}
            title="Find threads on one topic"
            onclick={findSimilar}
          ><Sparkles size={11} /> Similar</button>
        </div>
      {/if}
    </div>
    {#if similar}
      {#if suggestions === null}
        <div class="flex items-center justify-center gap-1.5 py-6 text-[11.5px] text-mute"><LoaderCircle size={13} class="animate-spin" /> Looking for threads on one topic</div>
      {:else if !suggestions.length}
        <p class="py-6 text-center text-[11.5px] text-mute">{failed || 'No threads look alike.'}</p>
      {:else}
        <div class="scroll-thin max-h-[60vh] space-y-2.5 overflow-y-auto">
          {#each suggestions as g (g.ids.join())}
            {@const members = threads.filter((t) => g.ids.includes(t.id))}
            {@const plan = planOf(g)}
            <section class="rounded-xl border border-line bg-panel/60 p-2.5" aria-label="Suggested merge">
              <div class="mb-1.5 flex items-center gap-1.5">
                <Tag size={12} class="shrink-0 text-accent" />
                <input
                  bind:value={g.name}
                  maxlength="60"
                  aria-label="Name of the merged thread"
                  class="min-w-0 flex-1 rounded-md border border-line bg-raised px-2 py-1 text-[12px] font-medium outline-none focus:border-accent"
                />
                <span class="shrink-0 rounded-full px-1.5 py-px text-[10px] {plan.target ? 'bg-line/50 text-mute' : 'bg-accent-soft text-accent'}">{plan.target ? 'existing' : 'new'}</span>
              </div>
              {#if g.terms.length}
                <div class="mb-1 truncate px-0.5 text-[10.5px] text-mute" title={g.terms.join(', ')}>About: {g.terms.join(', ')}</div>
              {/if}
              <div class="space-y-0.5" role="group" aria-label="Threads to merge">
                {#each members as t (t.id)}
                  <label
                    class="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1 text-[12px] transition-colors
                      {g.picked.includes(t.id) ? 'text-ink' : 'text-mute hover:text-ink'}"
                  >
                    <input type="checkbox" value={t.id} bind:group={g.picked} class="accent-accent" />
                    <span class="min-w-0 flex-1 truncate">{t.title}</span>
                    {#if plan.target?.id === t.id}<span class="shrink-0 text-[10px] text-accent">stays</span>{/if}
                    <span class="shrink-0 text-[10.5px] text-mute">{t.count}</span>
                  </label>
                {/each}
              </div>
              {#if plan.ok}
                <p class="mt-1.5 px-0.5 text-[11px] text-mute">{groupNote(plan.sources, g.name, plan.target)}</p>
              {/if}
              <div class="mt-2 flex justify-end">
                <button
                  class="flex items-center gap-1 rounded-lg bg-accent px-2.5 py-1 text-[11.5px] font-medium text-panel disabled:opacity-40"
                  disabled={!plan.ok || busy}
                  onclick={() => apply(g)}
                ><Merge size={12} /> Merge{plan.sources.length > 1 ? ` ${plan.sources.length}` : ''}</button>
              </div>
            </section>
          {/each}
        </div>
      {/if}
      <div class="mt-4 flex justify-end">
        <button class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:text-ink" onclick={onclose}>Close</button>
      </div>
    {:else}
    <div class="mb-1 text-[11px] text-mute" id="merge-from">Threads to merge</div>
    <div class="mb-3 max-h-48 space-y-0.5 overflow-y-auto" role="group" aria-labelledby="merge-from">
      {#each threads as t (t.id)}
        <label
          class="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] transition-colors
            {from.includes(t.id) ? 'bg-accent-soft text-ink' : 'text-mute hover:bg-line/40 hover:text-ink'}"
        >
          <input type="checkbox" value={t.id} bind:group={from} disabled={into === t.id} class="accent-accent" />
          <span class="min-w-0 flex-1 truncate">{t.title}</span>
          <span class="shrink-0 text-[10.5px] text-mute">{t.count}</span>
        </label>
      {/each}
    </div>
    <div class="mb-1 text-[11px] text-mute" id="merge-into">Into</div>
    <div class="max-h-48 space-y-0.5 overflow-y-auto" role="radiogroup" aria-labelledby="merge-into">
      {#each targets as t (t.id)}
        <label
          class="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] transition-colors
            {into === t.id ? 'bg-accent-soft text-ink' : 'text-mute hover:bg-line/40 hover:text-ink'}"
        >
          <input type="radio" name="merge-into" value={t.id} bind:group={into} class="accent-accent" />
          <span class="min-w-0 flex-1 truncate">{t.title}</span>
          <span class="shrink-0 text-[10.5px] text-mute">{t.count}</span>
        </label>
      {/each}
    </div>
    {#if sources.length && target}
      <p class="mt-3 text-[11.5px] text-mute">{mergeNote(sources, target)}</p>
    {/if}
    <div class="mt-4 flex justify-end gap-2">
      <button class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:text-ink" onclick={onclose}>Cancel</button>
      <button
        class="rounded-lg bg-accent px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40"
        disabled={!sources.length || !target || busy}
        onclick={submit}
      >Merge{sources.length > 1 ? ` ${sources.length}` : ''}</button>
    </div>
    {/if}
  </div>
</div>
