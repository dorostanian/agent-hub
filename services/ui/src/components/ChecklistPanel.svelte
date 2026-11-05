<script lang="ts">
  import { ChevronDown, Circle, CircleCheck, ListChecks, PanelRightClose, Plus, X } from '@lucide/svelte';
  import { addChecks, currentHost, deleteCheck, editCheck, store, toggleChecklist, viewOf } from '../lib/store.svelte';
  import { checklistOf, checkText } from '../lib/checklist';
  import type { ChecklistItem } from '../lib/types';

  // a thread's checklist: the remaining work (kept by the assistant with hub-checklist, and by
  // the user here). Desktop: a collapsible panel right of the chat; phones: a sheet from the right
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  const list = $derived(checklistOf(thread));

  let text = $state('');
  let showDone = $state(false);
  let busy = $state(false);
  const tid = $derived(thread?.id);
  $effect(() => {
    void tid;
    showDone = false;
    text = '';
  });
  // the sheet closes when the thread tab goes
  $effect(() => {
    if (!thread) store.checklistSheet = false;
  });

  async function add(e: Event) {
    e.preventDefault();
    const t = checkText(text);
    if (!host || !thread || !t || busy) return;
    busy = true;
    if (await addChecks(host.name, thread.id, [t])) text = '';
    busy = false;
  }
  const toggle = (c: ChecklistItem) => host && thread && editCheck(host.name, thread.id, c.id, { done: !c.done });
  const remove = (c: ChecklistItem) => host && thread && deleteCheck(host.name, thread.id, c.id);
</script>

{#snippet row(c: ChecklistItem)}
  <li class="group flex items-start gap-1.5 rounded-md px-1.5 py-1 hover:bg-line/30">
    <button
      class="mt-px shrink-0 rounded-full {c.done ? 'text-accent' : 'text-mute/70 hover:text-accent'}"
      onclick={() => toggle(c)}
      title={c.done ? 'Open again' : 'Mark done'}
      aria-label={c.done ? `Open again: ${c.text}` : `Mark done: ${c.text}`}
    >
      {#if c.done}<CircleCheck size={14} strokeWidth={1.75} />{:else}<Circle size={14} strokeWidth={1.75} />{/if}
    </button>
    <span class="min-w-0 flex-1 text-[12px] leading-snug break-words {c.done ? 'text-mute line-through decoration-mute/50' : ''}">{c.text}</span>
    <button
      class="mt-px shrink-0 rounded p-0.5 text-mute/60 opacity-0 group-hover:opacity-100 hover:text-danger focus:opacity-100 [@media(pointer:coarse)]:opacity-100"
      onclick={() => remove(c)}
      title="Remove"
      aria-label={`Remove: ${c.text}`}
    >
      <X size={12} />
    </button>
  </li>
{/snippet}

{#snippet body(close: () => void, sheet: boolean)}
  <div class="flex items-center gap-1.5 border-b border-line px-3 py-2.5">
    <ListChecks size={14} class="shrink-0 text-accent" strokeWidth={1.75} />
    <div class="min-w-0 flex-1">
      <div class="text-[12.5px] font-semibold">Checklist</div>
      <div class="truncate text-[10.5px] text-mute">{list.open.length} open{list.done.length ? ` · ${list.done.length} done` : ''} · {thread?.title}</div>
    </div>
    <button class="rounded-md p-1 text-mute hover:bg-line/50" onclick={close} title={sheet ? 'Close' : 'Collapse checklist'} aria-label={sheet ? 'Close checklist' : 'Collapse checklist'}>
      {#if sheet}<X size={15} />{:else}<PanelRightClose size={15} strokeWidth={1.75} />{/if}
    </button>
  </div>
  <div class="scroll-thin flex-1 overflow-y-auto px-1.5 py-2">
    {#if list.open.length}
      <ul class="space-y-0.5">
        {#each list.open as c (c.id)}{@render row(c)}{/each}
      </ul>
    {:else}
      <p class="px-1.5 py-1 text-[11.5px] text-mute">Nothing left to do here.</p>
    {/if}
    {#if list.done.length}
      <button class="mt-2 flex items-center gap-1 px-1.5 text-[11px] text-mute hover:text-ink" onclick={() => (showDone = !showDone)} aria-expanded={showDone}>
        <ChevronDown size={12} class="transition-transform {showDone ? '' : '-rotate-90'}" />{list.done.length} done
      </button>
      {#if showDone}
        <ul class="mt-1 space-y-0.5">
          {#each list.done as c (c.id)}{@render row(c)}{/each}
        </ul>
      {/if}
    {/if}
  </div>
  <form class="border-t border-line px-2 py-2 {sheet ? 'safe-bottom' : ''}" onsubmit={add}>
    <div class="flex items-center gap-1 rounded-lg border border-line bg-raised pr-1 focus-within:border-accent/60">
      <input bind:value={text} maxlength="200" placeholder="Add an item…" class="min-w-0 flex-1 bg-transparent px-2.5 py-1.5 text-[12px] outline-none" />
      <button class="rounded-md p-1 text-accent disabled:opacity-40" disabled={!checkText(text) || busy} aria-label="Add item"><Plus size={14} /></button>
    </div>
  </form>
{/snippet}

{#if thread}
  {#if store.checklistShown}
    <aside class="hidden w-72 shrink-0 flex-col border-l border-line bg-panel md:flex" data-checklist="panel">
      <div class="safe-top-gap-sm flex min-h-0 flex-1 flex-col">
        {@render body(toggleChecklist, false)}
      </div>
    </aside>
  {/if}
  {#if store.checklistSheet}
    <div class="md:hidden">
      <div class="fixed inset-0 z-40 bg-black/25" role="presentation" onclick={() => (store.checklistSheet = false)}></div>
      <section class="safe-top fixed inset-y-0 right-0 z-50 flex w-[85%] max-w-sm flex-col border-l border-line bg-panel shadow-2xl" data-checklist="sheet">
        {@render body(() => (store.checklistSheet = false), true)}
      </section>
    </div>
  {/if}
{/if}
