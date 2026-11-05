<script lang="ts">
  import { Trash2 } from '@lucide/svelte';
  import { deleteThread } from '../lib/store.svelte';
  import { deleteNote } from '../lib/threads';
  import type { Thread } from '../lib/types';

  let { host, thread, onclose }: { host: string; thread: Thread; onclose: () => void } = $props();
  let busy = $state(false);

  async function remove(messages: boolean) {
    if (busy) return;
    busy = true;
    await deleteThread(host, thread, messages);
    onclose();
  }

  function onKey(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    onclose();
  }

  function focus(node: HTMLElement) {
    node.focus();
  }
</script>

<svelte:window onkeydown={onKey} />

<div
  class="fixed inset-0 z-50 flex items-center justify-center bg-black/25 p-4"
  role="presentation"
  onclick={(e) => e.target === e.currentTarget && onclose()}
>
  <div
    class="w-full max-w-sm rounded-2xl border border-line bg-raised p-4 shadow-2xl"
    role="alertdialog"
    aria-modal="true"
    aria-labelledby="delete-title"
    aria-describedby="delete-note"
  >
    <h2 id="delete-title" class="mb-2 flex items-center gap-1.5 text-[13px] font-semibold">
      <Trash2 size={14} class="text-danger" /> Delete thread
    </h2>
    <p id="delete-note" class="text-[11.5px] break-words text-mute">{deleteNote(thread)}</p>
    <div class="mt-4 flex flex-wrap justify-end gap-2">
      <button use:focus class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:text-ink" onclick={onclose}>Cancel</button>
      {#if thread.count && !thread.inbox}
        <button
          class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-ink hover:bg-line/40 disabled:opacity-40"
          disabled={busy}
          onclick={() => remove(false)}
          title="Delete the thread, its messages move to the Inbox"
        >Keep messages</button>
      {/if}
      <button
        class="flex items-center gap-1 rounded-lg bg-danger px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40"
        disabled={busy}
        onclick={() => remove(thread.count > 0)}
      ><Trash2 size={12} /> {thread.count ? 'Delete all' : 'Delete'}</button>
    </div>
  </div>
</div>
