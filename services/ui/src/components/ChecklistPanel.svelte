<script lang="ts">
  import { Bot, ChevronDown, EyeOff, Flag, ListChecks, LoaderCircle, PanelRightClose, Play, Plus, RotateCcw, Trash2, User, X } from '@lucide/svelte';
  import type { Component } from 'svelte';
  import { addChecks, clearDismissed, currentHost, deleteCheck, editCheck, send, store, toast, toggleChecklist, viewOf, workOnCheck } from '../lib/store.svelte';
  import { checklistOf, checkText, isHuman, playText } from '../lib/checklist';
  import { inFlight } from '../lib/status';
  import type { ChecklistItem, ChecklistStatus } from '../lib/types';
  import { clock } from '../lib/util';
  import StatusCard from './StatusCard.svelte';

  // the assistant's status (Working on / Done today from hub-status, last activity) on top, then
  // a thread's checklist: the remaining work (kept by the assistant with hub-checklist, and by
  // the user here; none on All). Desktop: a collapsible panel right of the chat; phones: a sheet
  // from the right.
  // An open item has two actions, Work on this (opens a comment box under it: Run sends it,
  // the comment optional) and Dismiss; one in progress has none (the assistant ticks it done,
  // and done items do not show here)
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  const hasStatus = $derived(!!host && !!(host.status_html || inFlight(host) || host.activity?.last?.text));
  // items tapped (Work on this, Dismiss) leave the open list at once, before the hub answers
  let leaving = $state<number[]>([]);
  const all = $derived(checklistOf(thread));
  const list = $derived({ ...all, open: all.open.filter((c) => !leaving.includes(c.id)) });

  let text = $state('');
  // the item whose Work on this comment box is open, and its comment
  let commenting = $state<number | null>(null);
  let comment = $state('');
  let showDismissed = $state(false);
  let busy = $state(false);
  const tid = $derived(thread?.id);
  $effect(() => {
    void tid;
    showDismissed = false;
    text = '';
    commenting = null;
  });

  async function add(e: Event) {
    e.preventDefault();
    const t = checkText(text);
    if (!host || !thread || !t || busy) return;
    busy = true;
    if (await addChecks(host.name, thread.id, [t])) text = '';
    busy = false;
  }
  const setStatus = (c: ChecklistItem, status: ChecklistStatus) => host && thread && editCheck(host.name, thread.id, c.id, { status });
  const remove = (c: ChecklistItem) => host && thread && deleteCheck(host.name, thread.id, c.id);
  const clear = () => host && thread && clearDismissed(host.name, thread.id);
  // the play button: the open items go to the assistant as one message in this thread
  // ("[checklist] play t<id>: ..."); it starts workers on them and flags what it cannot do
  let playing = $state(false);
  function play() {
    if (!thread || playing || !list.open.length) return;
    send(playText(thread.id, list.open));
    toast('Sent to assistant');
    playing = true;
    setTimeout(() => (playing = false), 1500);
  }

  async function leave(c: ChecklistItem, call: () => Promise<unknown>) {
    if (leaving.includes(c.id)) return;
    leaving = [...leaving, c.id];
    await call();
    leaving = leaving.filter((id) => id !== c.id);
  }
  // Work on this: opens the comment box; Run gives the assistant "[checklist] work on: ..." in
  // this thread, with "comment: ..." when one was typed
  const openWork = (c: ChecklistItem) => {
    commenting = commenting === c.id ? null : c.id;
    comment = '';
  };
  function run(e: Event, c: ChecklistItem) {
    e.preventDefault();
    if (!host || !thread) return;
    const [h, id, note] = [host.name, thread.id, comment.trim()];
    commenting = null;
    leave(c, () => workOnCheck(h, id, c.id, note));
  }
  const focus = (node: HTMLInputElement) => node.focus();
  const dismiss = (c: ChecklistItem) => leave(c, async () => setStatus(c, 'dismissed'));

  type Act = { icon: Component<{ size?: number; strokeWidth?: number }>; label: string; run: (c: ChecklistItem) => unknown; danger?: boolean };
  const acts: Partial<Record<ChecklistStatus, Act[]>> = {
    open: [
      { icon: Play, label: 'Work on this', run: openWork },
      { icon: EyeOff, label: 'Dismiss', run: dismiss },
    ],
    dismissed: [
      { icon: RotateCcw, label: 'Restore', run: (c) => setStatus(c, 'open') },
      { icon: Trash2, label: 'Delete', run: remove, danger: true },
    ],
  };
</script>

{#snippet row(c: ChecklistItem)}
  <li class="group rounded-md px-1.5 py-1 hover:bg-line/30" data-check={c.status}>
    <div class="flex items-start gap-1.5">
      {#if c.status === 'dismissed'}
        <EyeOff size={14} strokeWidth={1.75} class="mt-px shrink-0 text-mute/50" />
      {:else if c.status === 'working'}
        <Play size={14} strokeWidth={1.75} class="mt-px shrink-0 text-accent/70" />
      {:else if c.blocked}
        <Flag size={13} strokeWidth={2} class="mt-px shrink-0 fill-danger/20 text-danger" data-check-flag aria-label="Flagged" />
      {/if}
      {#if c.status !== 'dismissed'}
        {#if isHuman(c)}
          <span class="mt-px shrink-0 text-mute/70" title="Needs you" data-check-kind="human"><User size={13} strokeWidth={1.75} /></span>
        {:else}
          <span class="mt-px shrink-0 text-mute/50" title="An agent can do this" data-check-kind="robot"><Bot size={13} strokeWidth={1.75} /></span>
        {/if}
      {/if}
      <span class="min-w-0 flex-1 text-[12px] leading-snug break-words {c.status === 'dismissed' ? 'text-mute' : ''}">
        {c.text}
        {#if c.blocked && c.status === 'open'}
          <span class="mt-0.5 block text-[11px] leading-snug font-medium text-danger" data-check-blocked>{c.blocked}</span>
        {/if}
      </span>
      <span class="-my-0.5 flex shrink-0 items-center opacity-0 group-hover:opacity-100 focus-within:opacity-100 [@media(pointer:coarse)]:opacity-100">
        {#each acts[c.status] ?? [] as a (a.label)}
          <button
            class="rounded p-0.5 text-mute/60 [@media(pointer:coarse)]:p-1.5 {a.danger ? 'hover:text-danger' : 'hover:text-accent'}"
            onclick={() => a.run(c)}
            title={a.label}
            aria-label={`${a.label}: ${c.text}`}
            aria-expanded={a.run === openWork ? commenting === c.id : undefined}
          >
            <a.icon size={12} strokeWidth={2} />
          </button>
        {/each}
      </span>
    </div>
    {#if commenting === c.id}
      <form class="mt-1 ml-5 flex items-center gap-0.5 rounded-lg border border-line bg-raised pr-0.5 focus-within:border-accent/60" onsubmit={(e) => run(e, c)} data-check-comment>
        <input
          use:focus
          bind:value={comment}
          maxlength="500"
          placeholder="Add a comment (optional)"
          aria-label={`Comment for: ${c.text}`}
          onkeydown={(e) => e.key === 'Escape' && (commenting = null)}
          class="min-w-0 flex-1 bg-transparent px-2 py-1 text-[11.5px] outline-none [@media(pointer:coarse)]:py-1.5"
        />
        <button type="button" class="rounded p-1 text-mute/70 hover:text-ink" onclick={() => (commenting = null)} title="Cancel" aria-label="Cancel"><X size={12} /></button>
        <button class="flex items-center gap-0.5 rounded-md bg-accent/10 px-1.5 py-0.5 text-[11px] font-medium text-accent hover:bg-accent/20" title="Run" aria-label={`Run: ${c.text}`}>
          <Play size={11} strokeWidth={2} />Run
        </button>
      </form>
    {/if}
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
      <div class="text-[12.5px] font-semibold">{thread ? 'Checklist' : 'Status'}</div>
      <div class="truncate text-[10.5px] text-mute">
        {#if thread}
          {list.open.length} open{list.working.length ? ` · ${list.working.length} in progress` : ''} · {thread.title}
        {:else}
          {host?.name} · a thread tab adds its checklist
        {/if}
      </div>
    </div>
    {#if thread}
      <button class="rounded-md p-1 text-mute/70 hover:bg-line/50 hover:text-accent disabled:opacity-50" onclick={play} disabled={playing || !list.open.length} title="Run checklist" aria-label="Run checklist" data-checklist-play>
        {#if playing}<LoaderCircle size={13} strokeWidth={1.75} class="animate-spin" />{:else}<Play size={13} strokeWidth={1.75} />{/if}
      </button>
    {/if}
    <button class="rounded-md p-1 text-mute hover:bg-line/50" onclick={close} title={sheet ? 'Close' : 'Collapse panel'} aria-label={sheet ? 'Close panel' : 'Collapse panel'}>
      {#if sheet}<X size={15} />{:else}<PanelRightClose size={15} strokeWidth={1.75} />{/if}
    </button>
  </div>
  {#if host && hasStatus}
    <div class="border-b border-line pb-1" data-checklist-section="status">
      <StatusCard bare />
      {#if host.activity?.last?.text}
        <div class="px-3.5 pb-1.5 text-[10.5px] text-mute">
          Last activity{host.activity.last.at ? ` ${clock(host.activity.last.at)}` : ''}: {host.activity.last.text}
        </div>
      {/if}
    </div>
  {/if}
  {#if thread}
    <div class="scroll-thin flex-1 overflow-y-auto px-1.5 py-2">
      {#if list.open.length}
        <ul class="space-y-0.5">
          {#each list.open as c, i (c.id)}
            {#if i > 0 && isHuman(list.open[i - 1]) && !isHuman(c)}
              <li class="mx-1.5 my-1 border-t border-line/70" role="separator" data-check-divider></li>
            {/if}
            {@render row(c)}
          {/each}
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
  {:else if !hasStatus}
    <p class="px-3 py-2.5 text-[11.5px] text-mute">No status yet.</p>
  {/if}
{/snippet}

{#if host}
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
