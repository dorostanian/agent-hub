<script lang="ts">
  import { ArrowUp } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { buttonState, canReply, REPLY_MAX, type NeedsEntry } from '../lib/status';
  import { toast } from '../lib/store.svelte';

  // a "Waiting on you" item's buttons and reply box: the bell card and the thread's sticky strip
  let { e }: { e: NeedsEntry } = $props();

  // label of a tap in flight (shows at once), reply draft, reply in flight
  let pending = $state<string | null>(null);
  let draft = $state('');
  let replying = $state<string | null>(null);
  const w = $derived(e.item);
  const typed = $derived(w.reply ?? replying);

  async function tap(label: string) {
    if (pending || w.answer) return;
    pending = label;
    try {
      await api.statusTap(e.host, e.index, label, w.text);
    } catch (err) {
      pending = null;
      toast(String(err));
    }
  }

  async function reply() {
    const text = draft.trim();
    if (!text || replying) return;
    replying = text;
    try {
      await api.statusReply(e.host, e.index, w.text, text);
      draft = '';
    } catch (err) {
      replying = null;
      toast(String(err));
    }
  }
</script>

{#if w.buttons.length}
  <div class="mt-1.5 flex flex-wrap gap-1">
    {#each w.buttons as b (b)}
      {@const st = buttonState(w, b, pending, !!replying)}
      <button
        class="rounded-full border px-2.5 py-0.5 text-[11.5px] transition-colors
          {st === 'chosen' ? 'border-accent bg-accent text-panel' : st === 'dim' ? 'border-line text-mute opacity-45' : 'border-line hover:border-accent/60 hover:text-accent'}"
        disabled={st !== 'idle'}
        onclick={() => tap(b)}
      >{b}{st === 'chosen' ? (w.answer ? ' ✓' : ' …') : ''}</button>
    {/each}
  </div>
{/if}
{#if typed}
  <div class="mt-1.5 flex items-baseline gap-1.5 text-[11.5px]">
    <span class="min-w-0 flex-1 truncate text-mute">↩ {typed}</span>
    <span class="shrink-0 text-accent">{w.reply ? '✓ sent' : 'sending…'}</span>
  </div>
{:else if canReply(w, pending, false)}
  <form
    class="mt-1.5 flex items-center gap-1"
    onsubmit={(ev) => {
      ev.preventDefault();
      reply();
    }}
  >
    <!-- 16px on phones: smaller inputs make iOS zoom in on focus (same as the composer) -->
    <input
      class="h-7 min-w-0 flex-1 rounded-full border border-line bg-panel px-2.5 text-[16px] outline-none placeholder:text-mute/70 focus:border-accent/60 md:text-[12px]"
      placeholder="Reply…"
      maxlength={REPLY_MAX}
      enterkeyhint="send"
      aria-label="Reply to: {w.text}"
      bind:value={draft}
    />
    <button
      type="submit"
      class="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent text-panel disabled:opacity-35"
      disabled={!draft.trim()}
      aria-label="Send reply"
    ><ArrowUp size={14} /></button>
  </form>
{/if}
