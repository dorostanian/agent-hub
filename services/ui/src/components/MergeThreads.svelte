<script lang="ts">
  import { untrack } from 'svelte';
  import { Merge } from '@lucide/svelte';
  import { mergeThread } from '../lib/store.svelte';
  import { mergeNote, mergeTargets } from '../lib/threads';
  import type { Thread } from '../lib/types';

  // opened fresh each time, so `start` only sets the first pick
  let { host, threads, start, onclose }: { host: string; threads: Thread[]; start: number; onclose: () => void } = $props();
  let from = $state(untrack(() => start));
  let into = $state<number | null>(null);
  let busy = $state(false);
  const source = $derived(threads.find((t) => t.id === from));
  const targets = $derived(mergeTargets(threads, from));
  const target = $derived(targets.find((t) => t.id === into));

  async function submit() {
    if (!source || !target || busy) return;
    busy = true;
    await mergeThread(host, source, target);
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
    <label class="mb-1 block text-[11px] text-mute" for="merge-from">Thread to merge</label>
    <select
      id="merge-from"
      bind:value={from}
      class="mb-3 w-full rounded-lg border border-line bg-panel px-2.5 py-1.5 text-[16px] outline-none focus:border-accent/50 md:text-[12px]"
    >
      {#each threads as t (t.id)}
        <option value={t.id}>{t.title} · {t.count} message{t.count === 1 ? '' : 's'}</option>
      {/each}
    </select>
    <div class="mb-1 text-[11px] text-mute" id="merge-into">Into</div>
    <div class="max-h-60 space-y-0.5 overflow-y-auto" role="radiogroup" aria-labelledby="merge-into">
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
    {#if source && target}
      <p class="mt-3 text-[11.5px] text-mute">{mergeNote(source, target)}</p>
    {/if}
    <div class="mt-4 flex justify-end gap-2">
      <button class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:text-ink" onclick={onclose}>Cancel</button>
      <button
        class="rounded-lg bg-accent px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40"
        disabled={!target || busy}
        onclick={submit}
      >Merge</button>
    </div>
  </div>
</div>
