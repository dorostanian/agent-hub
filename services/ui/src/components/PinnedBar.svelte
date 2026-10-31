<script lang="ts">
  import { tick } from 'svelte';
  import { ChevronDown, CornerDownRight, Pencil, Pin, X } from '@lucide/svelte';
  import { currentHost, openLink, pinThread, store, viewOf } from '../lib/store.svelte';
  import { PIN_MAX } from '../lib/threads';
  import { clock } from '../lib/util';

  // the open thread's pinned message, above its messages: set from a message's menu, here, or by
  // the assistant (hub-thread pin); every device gets it with the thread list
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  // keyed on the id: the thread object is replaced on every thread list update
  const tid = $derived(thread?.id);
  let open = $state(false);
  let long = $state(false);
  let editing = $state(false);
  let draft = $state('');
  let text: HTMLElement | undefined = $state();

  // another thread: collapsed, not editing
  $effect(() => {
    void tid;
    open = false;
    editing = false;
  });

  // long = the collapsed text is cut off
  $effect(() => {
    void thread?.pin;
    if (text && !open) long = text.scrollHeight > text.clientHeight + 1;
  });

  const by = $derived(thread?.pin_by === 'assistant' ? 'the assistant' : 'you');
  const title = $derived(thread?.pin_at ? `Pinned by ${by} · ${clock(thread.pin_at)}` : `Pinned by ${by}`);

  async function edit() {
    draft = thread?.pin ?? '';
    editing = true;
    await tick();
    const box = document.getElementById('pin-edit') as HTMLTextAreaElement | null;
    box?.focus();
    box?.setSelectionRange(draft.length, draft.length);
  }

  async function save() {
    if (!host || !thread) return;
    if (draft.trim() === (thread.pin ?? '').trim()) {
      editing = false;
      return;
    }
    if (await pinThread(host.name, thread.id, { text: draft.trim() })) editing = false;
  }

  function unpin() {
    if (host && thread && confirm('Unpin this message?')) pinThread(host.name, thread.id, { text: '' });
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      editing = false;
    } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      save();
    }
  }

  const icon = 'rounded p-1 text-mute hover:bg-line/40 hover:text-ink';
</script>

{#if thread && (thread.pin || editing)}
  <div class="shrink-0 border-b border-line/70 bg-accent-soft/40">
    <div class="mx-auto flex w-full max-w-3xl items-start gap-2 px-3 py-1.5 md:px-6">
      <span class="mt-[3px] shrink-0 text-accent" {title}><Pin size={12} /></span>
      {#if editing}
        <div class="min-w-0 flex-1">
          <textarea
            id="pin-edit"
            bind:value={draft}
            onkeydown={onKey}
            rows="3"
            maxlength={PIN_MAX}
            placeholder="Key facts of this thread: decisions, live config, links"
            aria-label="Pinned message"
            class="scroll-thin max-h-[40vh] w-full resize-y rounded-md border border-line bg-raised px-2 py-1 text-[16px] leading-snug outline-none focus:border-accent/50 md:text-[12px]"
          ></textarea>
          <div class="mt-0.5 flex items-center gap-1.5 pb-0.5 text-[11px]">
            <span class="text-mute/80 tabular-nums">{draft.length}/{PIN_MAX}</span>
            <span class="hidden text-mute/70 md:inline">· ⌘/Ctrl + Enter saves, Esc cancels</span>
            <button class="ml-auto rounded-md px-2 py-0.5 text-mute hover:bg-line/40 hover:text-ink" onclick={() => (editing = false)}>Cancel</button>
            <button class="rounded-md bg-accent px-2 py-0.5 text-panel" onclick={save}>{draft.trim() ? 'Save' : 'Unpin'}</button>
          </div>
        </div>
      {:else}
        <div
          bind:this={text}
          class="min-w-0 flex-1 text-[12px] leading-snug break-words whitespace-pre-line text-ink/90 {open ? 'scroll-thin max-h-[40vh] overflow-y-auto' : 'line-clamp-2'}"
          aria-label="Pinned message"
        >{thread.pin}</div>
        <div class="-my-0.5 flex shrink-0 items-center">
          {#if long || open}
            <button class={icon} onclick={() => (open = !open)} title={open ? 'Collapse' : 'Show all'} aria-label={open ? 'Collapse' : 'Show all'} aria-expanded={open}>
              <ChevronDown size={13} class="transition-transform {open ? 'rotate-180' : ''}" />
            </button>
          {/if}
          {#if thread.pin_msg}
            <button class={icon} onclick={() => openLink(`#m${thread.pin_msg}`)} title="Show the pinned message" aria-label="Show the pinned message">
              <CornerDownRight size={12} />
            </button>
          {/if}
          <button class={icon} onclick={edit} title="Edit pinned message" aria-label="Edit pinned message"><Pencil size={12} /></button>
          <button class="{icon} hover:text-danger" onclick={unpin} title="Unpin" aria-label="Unpin"><X size={12} /></button>
        </div>
      {/if}
    </div>
  </div>
{/if}
