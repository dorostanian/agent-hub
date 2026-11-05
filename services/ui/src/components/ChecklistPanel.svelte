<script lang="ts">
  import { ChevronDown, Circle, CircleCheck, EyeOff, ListChecks, PanelRightClose, Play, Plus, RotateCcw, Trash2, Undo2, X } from '@lucide/svelte';
  import type { Component } from 'svelte';
  import { addChecks, clearDismissed, currentHost, deleteCheck, editCheck, store, toggleChecklist, viewOf, workOnCheck } from '../lib/store.svelte';
  import { checklistOf, checkText } from '../lib/checklist';
  import type { ChecklistItem, ChecklistStatus } from '../lib/types';

  // a thread's checklist: the remaining work (kept by the assistant with hub-checklist, and by
  // the user here). Desktop: a collapsible panel right of the chat; phones: a sheet from the right
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  // items tapped (Work on this, Dismiss) leave the open list at once, before the hub answers
  let leaving = $state<number[]>([]);
  const all = $derived(checklistOf(thread));
  const list = $derived({ ...all, open: all.open.filter((c) => !leaving.includes(c.id)) });

  let text = $state('');
  let showDone = $state(false);
  let showDismissed = $state(false);
  let busy = $state(false);
  const tid = $derived(thread?.id);
  $effect(() => {
    void tid;
    showDone = false;
    showDismissed = false;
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
  const toggle = (c: ChecklistItem) => host && thread && editCheck(host.name, thread.id, c.id, { status: c.status === 'done' ? 'open' : 'done' });
  const setStatus = (c: ChecklistItem, status: ChecklistStatus) => host && thread && editCheck(host.name, thread.id, c.id, { status });
  const remove = (c: ChecklistItem) => host && thread && deleteCheck(host.name, thread.id, c.id);
  const clear = () => host && thread && clearDismissed(host.name, thread.id);

  async function leave(c: ChecklistItem, call: () => Promise<unknown>) {
    if (leaving.includes(c.id)) return;
    leaving = [...leaving, c.id];
    await call();
    leaving = leaving.filter((id) => id !== c.id);
  }
  // Work on this: the assistant gets "[checklist] work on: ..." in this thread
  const work = (c: ChecklistItem) => host && thread && leave(c, () => workOnCheck(host.name, thread.id, c.id));
  const dismiss = (c: ChecklistItem) => leave(c, async () => setStatus(c, 'dismissed'));

  type Act = { icon: Component<{ size?: number; strokeWidth?: number }>; label: string; run: (c: ChecklistItem) => unknown; danger?: boolean };
  const acts: Record<ChecklistStatus, Act[]> = {
    open: [
      { icon: Play, label: 'Work on this', run: work },
      { icon: EyeOff, label: 'Dismiss', run: dismiss },
    ],
    working: [{ icon: Undo2, label: 'Back to open', run: (c) => setStatus(c, 'open') }],
    done: [{ icon: X, label: 'Remove', run: remove, danger: true }],
    dismissed: [
      { icon: RotateCcw, label: 'Restore', run: (c) => setStatus(c, 'open') },
      { icon: Trash2, label: 'Delete', run: remove, danger: true },
    ],
  };
</script>

{#snippet row(c: ChecklistItem)}
  {@const done = c.status === 'done'}
  <li class="group flex items-start gap-1.5 rounded-md px-1.5 py-1 hover:bg-line/30" data-check={c.status}>
    {#if c.status === 'dismissed'}
      <EyeOff size={14} strokeWidth={1.75} class="mt-px shrink-0 text-mute/50" />
    {:else}
      <button
        class="mt-px shrink-0 rounded-full {done ? 'text-accent' : c.status === 'working' ? 'text-accent/70 hover:text-accent' : 'text-mute/70 hover:text-accent'}"
        onclick={() => toggle(c)}
        title={done ? 'Open again' : 'Mark done'}
        aria-label={done ? `Open again: ${c.text}` : `Mark done: ${c.text}`}
      >
        {#if done}<CircleCheck size={14} strokeWidth={1.75} />{:else}<Circle size={14} strokeWidth={1.75} />{/if}
      </button>
    {/if}
    <span class="min-w-0 flex-1 text-[12px] leading-snug break-words {done ? 'text-mute line-through decoration-mute/50' : c.status === 'dismissed' ? 'text-mute' : ''}">{c.text}</span>
    <span class="-my-0.5 flex shrink-0 items-center opacity-0 group-hover:opacity-100 focus-within:opacity-100 [@media(pointer:coarse)]:opacity-100">
      {#each acts[c.status] ?? [] as a (a.label)}
        <button
          class="rounded p-0.5 text-mute/60 [@media(pointer:coarse)]:p-1.5 {a.danger ? 'hover:text-danger' : 'hover:text-accent'}"
          onclick={() => a.run(c)}
          title={a.label}
          aria-label={`${a.label}: ${c.text}`}
        >
          <a.icon size={12} strokeWidth={2} />
        </button>
      {/each}
    </span>
  </li>
{/snippet}

{#snippet folded(items: ChecklistItem[], label: string, open: boolean, flip: () => void)}
  <button class="mt-2 flex items-center gap-1 px-1.5 text-[11px] text-mute hover:text-ink" onclick={flip} aria-expanded={open}>
    <ChevronDown size={12} class="transition-transform {open ? '' : '-rotate-90'}" />{items.length} {label}
  </button>
  {#if open}
    <ul class="mt-1 space-y-0.5">
      {#each items as c (c.id)}{@render row(c)}{/each}
    </ul>
  {/if}
{/snippet}

{#snippet body(close: () => void, sheet: boolean)}
  <div class="flex items-center gap-1.5 border-b border-line px-3 py-2.5">
    <ListChecks size={14} class="shrink-0 text-accent" strokeWidth={1.75} />
    <div class="min-w-0 flex-1">
      <div class="text-[12.5px] font-semibold">Checklist</div>
      <div class="truncate text-[10.5px] text-mute">
        {list.open.length} open{list.working.length ? ` · ${list.working.length} in progress` : ''}{list.done.length ? ` · ${list.done.length} done` : ''} · {thread?.title}
      </div>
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
    {#if list.working.length}
      <div class="mt-2 flex items-center gap-1 px-1.5 text-[11px] text-mute" data-checklist-section="working">
        <Play size={11} class="text-accent" />In progress
      </div>
      <ul class="mt-1 space-y-0.5">
        {#each list.working as c (c.id)}{@render row(c)}{/each}
      </ul>
    {/if}
    {#if list.done.length}
      {@render folded(list.done, 'done', showDone, () => (showDone = !showDone))}
    {/if}
    {#if list.dismissed.length}
      {@render folded(list.dismissed, 'dismissed', showDismissed, () => (showDismissed = !showDismissed))}
      {#if showDismissed}
        <button class="mt-1 ml-1.5 flex items-center gap-1 rounded px-1 py-0.5 text-[11px] text-mute hover:text-danger" onclick={clear} title="Delete every dismissed item">
          <Trash2 size={11} />Clear dismissed
        </button>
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
