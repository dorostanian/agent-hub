<script lang="ts">
  import { untrack } from 'svelte';
  import { Merge } from '@lucide/svelte';
  import { mergeThread } from '../lib/store.svelte';
  import { mergeNote, mergeTargets } from '../lib/threads';
  import type { Thread } from '../lib/types';

  // opened fresh each time, so `start` only sets the first pick
  let { host, threads, start, onclose }: { host: string; threads: Thread[]; start: number; onclose: () => void } = $props();
  let from = $state<number[]>(untrack(() => [start]));
  let into = $state<number | null>(null);
  let busy = $state(false);
  const sources = $derived(threads.filter((t) => from.includes(t.id)));
  const targets = $derived(mergeTargets(threads, from));
  const target = $derived(targets.find((t) => t.id === into));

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
  <div class="w-full max-w-sm rounded-2xl border border-line bg-raised p-4 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="merge-title">
    <h2 id="merge-title" class="mb-3 flex items-center gap-1.5 text-[13px] font-semibold">
      <Merge size={14} class="text-accent" /> Merge threads
    </h2>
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
  </div>
</div>
