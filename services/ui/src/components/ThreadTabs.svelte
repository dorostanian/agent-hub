<script lang="ts">
  import { Bell, BellOff, Inbox, Merge, Plus, Trash2 } from '@lucide/svelte';
  import { currentHost, newThread, renameThread, seenOf, setView, store, toggleThreadMute, viewOf } from '../lib/store.svelte';
  import { hasNew, inboxFirst, mergeTargets } from '../lib/threads';
  import { ago, longpress } from '../lib/util';
  import type { Thread, View } from '../lib/types';
  import DeleteThread from './DeleteThread.svelte';
  import MergeThreads from './MergeThreads.svelte';

  // Inbox · threads (latest message first) · +; a dot marks unseen assistant messages;
  // messages with no topic yet sit in the Inbox until the assistant files them; desktop tabs show
  // how long ago each thread changed (refreshed once a minute)
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const seen = $derived(host ? seenOf(host.name) : {});
  const threads = $derived(host ? inboxFirst(store.threads[host.name] ?? []) : []);
  // the thread being renamed, or 'new' for the "+" box, and its text
  let editing = $state<number | 'new' | null>(null);
  let draft = $state('');
  // the merge dialog, open with this thread picked first
  let merging = $state<number | null>(null);
  // the delete dialog, for this thread (gone when the thread is: deleted on another device)
  let deleting = $state<number | null>(null);
  const doomed = $derived(threads.find((t) => t.id === deleting));
  let strip: HTMLElement | undefined = $state();

  // another assistant has its own threads: close the merge dialog
  // (keyed on the name: the host object is replaced on every status update)
  const hostName = $derived(host?.name);
  $effect(() => {
    void hostName;
    merging = null;
    deleting = null;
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
    deleting = t.id;
  }

  // the open thread first, else the first in the strip
  function startMerge(t?: Thread) {
    editing = null;
    merging = t?.id ?? (typeof view === 'number' ? view : threads[0]?.id) ?? null;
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
  const full = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  const box =
    'w-36 shrink-0 rounded-full border border-accent/50 bg-raised px-2.5 py-0.5 text-[16px] outline-none md:text-[11px]';
</script>

{#if host}
  <nav bind:this={strip} class="no-scrollbar flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line/70 px-3 py-1.5 md:px-4" aria-label="Threads">
    {#each threads as t (t.id)}
      {#if editing === t.id}
        <span class="flex shrink-0 items-center gap-0.5">
          <input use:focus bind:value={draft} onkeydown={onKey} onblur={save} maxlength="60" class={box} aria-label="Thread title" />
          <button
            class="rounded-full p-1 text-mute hover:text-accent"
            onmousedown={(e) => e.preventDefault()}
            onclick={() => toggleThreadMute(host.name, t)}
            title={t.muted ? 'Unmute thread' : 'Mute thread on all devices (no push, toast or sound)'}
            aria-label={t.muted ? 'Unmute thread' : 'Mute thread'}
            aria-pressed={!!t.muted}
          >{#if t.muted}<Bell size={12} />{:else}<BellOff size={12} />{/if}</button>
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
            title={t.inbox ? 'Delete the Inbox (with its messages)' : 'Delete thread (with its messages, or keep them in the Inbox)'}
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
          title={`${t.title} · ${t.count} message${t.count === 1 ? '' : 's'}${t.inbox ? ', the ones with no topic yet' : ''} · updated ${full(t.last_at)} ${t.muted ? ' · muted' : ''} (double-click or hold to ${t.inbox ? '' : 'rename, '}mute, merge or delete)`}
        >
          {#if t.inbox}<Inbox size={11} class="shrink-0" />{/if}
          <span class="max-w-[160px] truncate">{t.title}</span>
          {#if t.muted}<BellOff size={10} class="shrink-0 text-mute/70" aria-label="muted" />{/if}
          <span class="hidden shrink-0 text-[10px] text-mute/70 tabular-nums md:inline">{ago(t.last_at, store.minute)}</span>
          {#if view !== t.id && hasNew(t, seen[t.id], host.last_read_id)}
            <span class="size-1.5 shrink-0 rounded-full bg-danger" aria-label="new messages"></span>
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
    {#if threads.length > 1}
      <button class="shrink-0 rounded-full p-1 text-mute hover:bg-line/40 hover:text-ink" onclick={() => startMerge()} title="Merge threads" aria-label="Merge threads">
        <Merge size={12} />
      </button>
    {/if}
  </nav>
  {#if merging !== null}
    <MergeThreads host={host.name} {threads} start={merging} onclose={() => (merging = null)} />
  {/if}
  {#if doomed}
    <DeleteThread host={host.name} thread={doomed} onclose={() => (deleting = null)} />
  {/if}
{/if}
