<script lang="ts">
  import { Bot, Trash2 } from '@lucide/svelte';
  import { fade, scale } from 'svelte/transition';
  import { deleteRows, store } from '../lib/store.svelte';
  import { deleteQuestion } from '../lib/rowdelete';
  import { workerHue } from '../lib/worker';
  import Spinner from './Spinner.svelte';

  // confirm before subagent rows go: one row (with its text) or every row of one agent
  const d = $derived(store.rowDelete);
  let busy = $state(false);
  let box: HTMLDivElement | undefined = $state();
  let back: HTMLElement | null = null;

  function close() {
    store.rowDelete = null;
    back?.focus({ preventScroll: true });
    back = null;
  }

  async function confirm() {
    if (!d || busy) return;
    busy = true;
    await deleteRows(d);
    busy = false;
    close();
  }

  // Esc closes, Tab stays inside the dialog; keys never reach the page behind it
  function onKey(e: KeyboardEvent) {
    e.stopPropagation();
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
    } else if (e.key === 'Tab' && box) {
      const list = [...box.querySelectorAll<HTMLElement>('button:not([disabled])')];
      const i = list.indexOf(document.activeElement as HTMLElement);
      const next = e.shiftKey ? (i <= 0 ? list.length - 1 : i - 1) : i === list.length - 1 ? 0 : i + 1;
      e.preventDefault();
      list[next]?.focus();
    }
  }

  function focus(node: HTMLElement) {
    back = document.activeElement as HTMLElement | null;
    node.focus();
  }
</script>

{#if d}
  <div
    class="fixed inset-0 z-50 flex items-end justify-center bg-black/30 p-3 sm:items-center sm:p-4"
    role="presentation"
    transition:fade={{ duration: 120 }}
    onclick={(e) => e.target === e.currentTarget && close()}
    onkeydown={onKey}
    data-row-delete
  >
    <div
      bind:this={box}
      class="w-full max-w-sm rounded-2xl border border-line bg-raised p-4 shadow-2xl"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="rowdel-title"
      aria-describedby="rowdel-note"
      transition:scale={{ start: 0.96, duration: 140 }}
    >
      <div class="flex items-start gap-3">
        <span class="flex size-8 shrink-0 items-center justify-center rounded-full bg-danger/12 text-danger">
          <Trash2 size={15} strokeWidth={1.75} />
        </span>
        <div class="min-w-0 flex-1">
          <h2 id="rowdel-title" class="text-[13px] font-semibold">{d.id ? 'Delete row' : 'Delete subagent rows'}</h2>
          <p id="rowdel-note" class="mt-1 text-[11.5px] break-words text-mute">{deleteQuestion(d)}</p>
        </div>
      </div>
      <div class="mt-3 rounded-lg border-l-2 bg-line/25 px-2.5 py-1.5 text-[11.5px] text-mute" style="border-left-color: hsl({workerHue(d.name)} 35% 55% / 0.6)">
        <span class="flex min-w-0 items-center gap-1 text-[10.5px] font-medium" style="color: hsl({workerHue(d.name)} 40% 62%)">
          <Bot size={10} class="shrink-0" /><span class="truncate">{d.name}</span>
          {#if !d.id}<span class="ml-auto shrink-0 font-normal text-mute/80 tabular-nums">{d.count} {d.count === 1 ? 'row' : 'rows'}</span>{/if}
        </span>
        {#if d.preview}<p class="mt-0.5 truncate" title={d.preview} data-row-preview>{d.preview}</p>{/if}
      </div>
      <div class="mt-4 flex justify-end gap-2">
        <button use:focus class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:bg-line/30 hover:text-ink" onclick={close}>Cancel</button>
        <button
          class="flex items-center gap-1 rounded-lg bg-danger/85 px-3 py-1.5 text-[12px] font-medium text-panel transition-colors hover:bg-danger disabled:opacity-40"
          disabled={busy}
          aria-busy={busy}
          onclick={confirm}
          data-row-delete-confirm
        >{#if busy}<Spinner size={12} class="" label="Deleting" />{:else}<Trash2 size={12} />{/if} Delete</button>
      </div>
    </div>
  </div>
{/if}
