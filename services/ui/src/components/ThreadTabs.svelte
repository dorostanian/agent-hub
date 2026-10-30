<script lang="ts">
  import { Inbox, Layers, Merge, Plus, Trash2, X } from '@lucide/svelte';
  import { currentHost, deleteThread, mergeThread, newThread, renameThread, seenOf, setView, store, viewOf } from '../lib/store.svelte';
  import { hasNew, mergeTargets } from '../lib/threads';
  import { longpress } from '../lib/util';
  import type { Thread, View } from '../lib/types';

  // All · Unsorted · threads (latest first) · +; a dot marks unseen assistant messages
  const host = $derived(currentHost());
  const threads = $derived(host ? (store.threads[host.name] ?? []) : []);
  const view = $derived(host ? viewOf(host.name) : 'all');
  const seen = $derived(host ? seenOf(host.name) : {});
  // the thread being renamed, or 'new' for the "+" box, and its text
  let editing = $state<number | 'new' | null>(null);
  let draft = $state('');
  // the thread being merged: the strip then lists the threads it can go into
  let merging = $state<Thread | null>(null);
  let strip: HTMLElement | undefined = $state();

  // another assistant has its own threads: drop a merge in progress
  $effect(() => {
    void host?.name;
    merging = null;
  });

  // the open tab stays in sight
  $effect(() => {
    void view;
    strip?.querySelector('[aria-current=page]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  });

  const open = (v: View) => host && setView(host.name, v);

  function edit(t: Thread) {
    editing = t.id;
    draft = t.title;
  }

  function startNew() {
    editing = 'new';
    draft = '';
  }

  async function save() {
    const which = editing;
    editing = null;
    if (!host || which === null) return;
    if (which === 'new') await newThread(draft);
    else {
      const t = threads.find((x) => x.id === which);
      if (t) await renameThread(host.name, t, draft);
    }
  }

  function remove(t: Thread) {
    editing = null;
    if (host) deleteThread(host.name, t);
  }

  function startMerge(t: Thread) {
    editing = null;
    merging = t;
  }

  function mergeInto(into: Thread) {
    const from = merging;
    merging = null;
    if (host && from) mergeThread(host.name, from, into);
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Enter') {
      e.preventDefault();
      save();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      editing = null;
    }
  }

  function focus(node: HTMLInputElement) {
    node.focus();
    node.select();
  }

  const tab = (on: boolean) =>
    'flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] select-none ' +
    (on ? 'border-accent/40 bg-accent-soft text-ink' : 'border-line/70 text-mute hover:bg-line/40 hover:text-ink');
  const box =
    'w-36 shrink-0 rounded-full border border-accent/50 bg-raised px-2.5 py-0.5 text-[16px] outline-none md:text-[11px]';
</script>

{#if host}
  <nav bind:this={strip} class="no-scrollbar flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line/70 px-3 py-1.5 md:px-4" aria-label="Threads">
    <button class={tab(view === 'all')} aria-current={view === 'all' ? 'page' : undefined} onclick={() => open('all')} title="Every message">
      <Layers size={11} class="shrink-0" /> All
    </button>
    <button class={tab(view === 'unsorted')} aria-current={view === 'unsorted' ? 'page' : undefined} onclick={() => open('unsorted')} title="Messages in no thread yet">
      <Inbox size={11} class="shrink-0" /> Unsorted
    </button>
    {#if merging}
      <span class="shrink-0 px-1 text-[11px] text-mute">Merge <span class="text-ink">{merging.title}</span> into</span>
      {#each mergeTargets(threads, merging.id) as t (t.id)}
        <button class={tab(false)} onclick={() => mergeInto(t)} title="Move every message of {merging.title} into {t.title}">
          <span class="max-w-[160px] truncate">{t.title}</span>
        </button>
      {/each}
      <button class="shrink-0 rounded-full p-1 text-mute hover:text-ink" onclick={() => (merging = null)} title="Cancel merge" aria-label="Cancel merge">
        <X size={12} />
      </button>
    {:else}
    {#each threads as t (t.id)}
      {#if editing === t.id}
        <span class="flex shrink-0 items-center gap-0.5">
          <input use:focus bind:value={draft} onkeydown={onKey} onblur={save} maxlength="60" class={box} aria-label="Thread title" />
          {#if mergeTargets(threads, t.id).length}
            <button
              class="rounded-full p-1 text-mute hover:text-accent"
              onmousedown={(e) => e.preventDefault()}
              onclick={() => startMerge(t)}
              title="Merge into another thread"
              aria-label="Merge into another thread"
            ><Merge size={12} /></button>
          {/if}
          <button
            class="rounded-full p-1 text-mute hover:text-danger"
            onmousedown={(e) => e.preventDefault()}
            onclick={() => remove(t)}
            title="Delete thread (its messages go back to Unsorted)"
            aria-label="Delete thread"
          ><Trash2 size={12} /></button>
        </span>
      {:else}
        <button
          class={tab(view === t.id)}
          aria-current={view === t.id ? 'page' : undefined}
          onclick={() => open(t.id)}
          ondblclick={() => edit(t)}
          use:longpress={() => edit(t)}
          title={`${t.title} · ${t.count} message${t.count === 1 ? '' : 's'} (double-click or hold to rename, merge or delete)`}
        >
          <span class="max-w-[160px] truncate">{t.title}</span>
          {#if view !== t.id && hasNew(t, seen[t.id], host.last_read_id)}
            <span class="size-1.5 shrink-0 rounded-full bg-accent" aria-label="new messages"></span>
          {/if}
        </button>
      {/if}
    {/each}
    {#if editing === 'new'}
      <input use:focus bind:value={draft} onkeydown={onKey} onblur={save} maxlength="60" placeholder="New thread" class={box} aria-label="New thread title" />
    {:else}
      <button class="shrink-0 rounded-full border border-dashed border-line/70 p-1 text-mute hover:bg-line/40 hover:text-ink" onclick={startNew} title="New thread" aria-label="New thread">
        <Plus size={12} />
      </button>
    {/if}
    {/if}
  </nav>
{/if}
