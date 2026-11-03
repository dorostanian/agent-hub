<script lang="ts">
  import { tick } from 'svelte';
  import { ArrowDown, ArrowUp, ChevronDown, ChevronUp, CornerDownRight, Pencil, Pin, Plus, Trash2 } from '@lucide/svelte';
  import { addPin, currentHost, deletePin, editPin, openLink, orderPins, refOpts, store, viewOf } from '../lib/store.svelte';
  import { layout } from '../lib/rich';
  import { PIN_COUNT, PIN_MAX, PIN_TITLE_MAX, movePin, pinCount } from '../lib/threads';
  import type { Pin as PinT } from '../lib/types';
  import { clock, enhance } from '../lib/util';

  // the open thread's pins, above its messages: added from a message's menu, here, or by the
  // assistant (hub-thread pin); every device gets them with the thread list. Collapsed it shows
  // the first pin; open, every pin with edit, delete, reorder and add
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  const pins = $derived(thread?.pins ?? []);
  // keyed on the id: the thread object is replaced on every thread list update
  const tid = $derived(thread?.id);
  let open = $state(false);
  // the pin being edited, or 'new' for the add box, and its draft
  let editing = $state<number | 'new' | null>(null);
  let draft = $state('');
  let draftTitle = $state('');
  // per pin: its text is cut off (long), shown in full (more)
  let long = $state<Record<number, boolean>>({});
  let more = $state<Record<number, boolean>>({});

  // another thread: collapsed, not editing
  $effect(() => {
    void tid;
    open = false;
    editing = null;
    more = {};
  });

  // the pin being edited went (deleted on another device)
  $effect(() => {
    if (typeof editing === 'number' && !pins.some((p) => p.id === editing)) editing = null;
  });

  /** Svelte action: tells whether the clamped text of pin `id` is cut off. */
  function fits(node: HTMLElement, id: number) {
    const check = () => (long[id] = node.scrollHeight > node.clientHeight + 1);
    const ro = new ResizeObserver(check);
    ro.observe(node);
    check();
    return { destroy: () => ro.disconnect() };
  }

  const byLine = (p: PinT) => `Pinned by ${p.by === 'assistant' ? 'the assistant' : 'you'} · ${clock(p.updated_at)}`;

  async function edit(p: PinT | 'new') {
    editing = p === 'new' ? 'new' : p.id;
    draft = p === 'new' ? '' : p.text;
    draftTitle = p === 'new' ? '' : p.title;
    await tick();
    const box = document.getElementById('pin-edit') as HTMLTextAreaElement | null;
    box?.focus();
    box?.setSelectionRange(draft.length, draft.length);
  }

  async function save() {
    if (!host || !thread || editing === null) return;
    const text = draft.trim();
    const title = draftTitle.trim();
    if (editing === 'new') {
      if (text && (await addPin(host.name, thread.id, { text, title }))) editing = null;
      return;
    }
    const p = pins.find((x) => x.id === editing);
    if (!p) return;
    if (!text) return remove(p);
    if (text === p.text.trim() && title === p.title) {
      editing = null;
      return;
    }
    if (await editPin(host.name, thread.id, p.id, { text, title })) editing = null;
  }

  async function remove(p: PinT) {
    if (!host || !thread || !confirm(p.title ? `Delete the pin "${p.title}"?` : 'Delete this pin?')) return;
    if (await deletePin(host.name, thread.id, p.id)) {
      if (editing === p.id) editing = null;
    }
  }

  function move(i: number, to: number) {
    if (host && thread) orderPins(host.name, thread.id, movePin(pins.map((p) => p.id), i, to));
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      editing = null;
    } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      save();
    }
  }

  // a tap on the collapsed pin opens the stack; links, code and refs in it keep working
  function expand(e: MouseEvent | KeyboardEvent) {
    if (e instanceof KeyboardEvent && e.key !== 'Enter' && e.key !== ' ') return;
    if ((e.target as HTMLElement).closest('a, code, pre, button')) return;
    e.preventDefault();
    open = true;
  }

  const icon = 'rounded p-1 text-mute hover:bg-line/40 hover:text-ink disabled:opacity-30 disabled:hover:bg-transparent';
  const first = $derived(pins[0]);
</script>

{#snippet editor(p: PinT | null, i: number)}
  <div class="min-w-0 flex-1 space-y-1">
    <input
      bind:value={draftTitle}
      onkeydown={onKey}
      maxlength={PIN_TITLE_MAX}
      placeholder="Title (optional)"
      aria-label="Pin title"
      class="w-full rounded-md border border-line bg-raised px-2 py-0.5 text-[16px] font-medium outline-none focus:border-accent/50 md:text-[12px]"
    />
    <textarea
      id="pin-edit"
      bind:value={draft}
      onkeydown={onKey}
      rows="3"
      maxlength={PIN_MAX}
      placeholder="Key facts: decisions, live config, links. **bold**, `code`, • bullets"
      aria-label="Pin text"
      class="scroll-thin max-h-[40vh] w-full resize-y rounded-md border border-line bg-raised px-2 py-1 text-[16px] leading-snug outline-none focus:border-accent/50 md:text-[12px]"
    ></textarea>
    <div class="flex items-center gap-1 pb-0.5 text-[11px]">
      {#if p && pins.length > 1}
        <button class={icon} disabled={i === 0} onclick={() => move(i, i - 1)} title="Move up" aria-label="Move up"><ArrowUp size={12} /></button>
        <button class={icon} disabled={i === pins.length - 1} onclick={() => move(i, i + 1)} title="Move down" aria-label="Move down"><ArrowDown size={12} /></button>
      {/if}
      <span class="text-mute/80 tabular-nums">{[...draft].length}/{PIN_MAX}</span>
      <span class="hidden text-mute/70 md:inline">· ⌘/Ctrl + Enter saves, Esc cancels</span>
      <button class="ml-auto rounded-md px-2 py-0.5 text-mute hover:bg-line/40 hover:text-ink" onclick={() => (editing = null)}>Cancel</button>
      <button class="rounded-md bg-accent px-2 py-0.5 text-panel disabled:opacity-40" disabled={!p && !draft.trim()} onclick={save}>
        {p ? (draft.trim() ? 'Save' : 'Delete') : 'Pin'}
      </button>
    </div>
  </div>
{/snippet}

{#if host && thread && first}
  <div class="shrink-0 border-b border-line/70 bg-accent-soft/40">
    <div class="mx-auto w-full max-w-3xl px-3 py-1.5 md:px-6">
      {#if !open}
        <div class="flex items-start gap-2">
          <span class="mt-[3px] shrink-0 text-accent" title={byLine(first)}><Pin size={12} /></span>
          <div
            role="button"
            tabindex="0"
            class="min-w-0 flex-1 cursor-pointer"
            onclick={expand}
            onkeydown={expand}
            aria-label="Pins, tap to show all"
          >
            {#if first.title}<div class="truncate text-[11px] leading-snug font-semibold text-ink">{first.title}</div>{/if}
            <div class="rich overflow-hidden text-[12px] text-ink/90 {first.title ? 'max-h-[1.6em]' : 'max-h-[3.2em]'}" use:enhance={refOpts(host.name)}>{@html layout(first.html)}</div>
          </div>
          <button
            class="-my-0.5 flex shrink-0 items-center gap-0.5 rounded-md px-1.5 py-1 text-[11px] text-mute hover:bg-line/40 hover:text-ink"
            onclick={() => (open = true)}
            title="Show {pins.length > 1 ? `all ${pins.length} pins` : 'the pin'}"
            aria-label="Show {pinCount(pins.length)}"
            aria-expanded="false"
          >
            {#if pins.length > 1}<span class="tabular-nums">{pinCount(pins.length)}</span>{/if}
            <ChevronDown size={13} />
          </button>
        </div>
      {:else}
        <div class="scroll-thin max-h-[55vh] space-y-1 overflow-y-auto">
          {#each pins as p, i (p.id)}
            <div class="flex items-start gap-1.5 rounded-md border border-line/50 bg-panel/60 px-2 py-1.5">
              <span class="mt-[2px] w-3 shrink-0 text-center text-[10px] text-accent tabular-nums" title={byLine(p)}>{i + 1}</span>
              {#if editing === p.id}
                {@render editor(p, i)}
              {:else}
                <div class="min-w-0 flex-1">
                  {#if p.title}<div class="text-[11px] leading-snug font-semibold text-ink">{p.title}</div>{/if}
                  <div class="rich text-[12px] text-ink/90 {more[p.id] ? '' : 'max-h-[9.6em] overflow-hidden'}" use:fits={p.id} use:enhance={refOpts(host.name)}>{@html layout(p.html)}</div>
                  {#if long[p.id] || more[p.id]}
                    <button class="text-[11px] text-accent hover:underline" onclick={() => (more[p.id] = !more[p.id])}>{more[p.id] ? 'less' : 'more'}</button>
                  {/if}
                </div>
                <div class="-my-0.5 flex shrink-0 items-center">
                  {#if p.message_id}
                    <button class={icon} onclick={() => openLink(`#m${p.message_id}`)} title="Show the message it came from" aria-label="Show the message it came from">
                      <CornerDownRight size={12} />
                    </button>
                  {/if}
                  <button class={icon} onclick={() => edit(p)} title="Edit or move" aria-label="Edit pin {i + 1}"><Pencil size={12} /></button>
                  <button class="{icon} hover:text-danger" onclick={() => remove(p)} title="Delete" aria-label="Delete pin {i + 1}"><Trash2 size={12} /></button>
                </div>
              {/if}
            </div>
          {/each}
          {#if editing === 'new'}
            <div class="flex items-start gap-1.5 rounded-md border border-accent/30 bg-panel/60 px-2 py-1.5">
              <span class="mt-[3px] w-3 shrink-0 text-accent"><Plus size={11} /></span>
              {@render editor(null, pins.length)}
            </div>
          {/if}
        </div>
        <div class="flex items-center gap-2 pt-1 text-[11px] text-mute">
          {#if editing !== 'new'}
            <button
              class="flex items-center gap-1 rounded-md px-1.5 py-0.5 hover:bg-line/40 hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent"
              disabled={pins.length >= PIN_COUNT}
              title={pins.length >= PIN_COUNT ? `At most ${PIN_COUNT} pins: edit or delete one` : 'Add a pin'}
              onclick={() => edit('new')}
            >
              <Plus size={12} /> Add pin
            </button>
          {/if}
          <span class="text-mute/70 tabular-nums">{pins.length}/{PIN_COUNT}</span>
          <button class="ml-auto flex items-center gap-1 rounded-md px-1.5 py-0.5 hover:bg-line/40 hover:text-ink" onclick={() => ((open = false), (editing = null))} aria-expanded="true">
            <ChevronUp size={12} /> Collapse
          </button>
        </div>
      {/if}
    </div>
  </div>
{/if}
