<script lang="ts">
  import { ArrowUp, Check, CornerDownRight } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { buttonState, isOpen, itemReplyBox, REPLY_MAX } from '../lib/status';
  import { refOpts, toast } from '../lib/store.svelte';
  import type { Msg } from '../lib/types';
  import { enhance } from '../lib/util';

  // per-item decisions inside a message (hub-notify --items): same buttons and reply box as
  // the "Needs you" cards; the hub keeps each answer, so the row stays answered after reload
  let { m }: { m: Msg } = $props();

  // per item index: label of a tap in flight, reply draft, reply in flight
  let pending = $state<Record<number, string>>({});
  let drafts = $state<Record<number, string>>({});
  let replying = $state<Record<number, string>>({});

  async function tap(i: number, label: string) {
    const w = m.items![i];
    if (pending[i] || !isOpen(w)) return;
    pending[i] = label;
    try {
      await api.itemTap(m.id, i, label, w.text);
    } catch (err) {
      delete pending[i];
      toast(String(err));
    }
  }

  async function reply(i: number) {
    const text = drafts[i]?.trim();
    if (!text || replying[i]) return;
    replying[i] = text;
    try {
      await api.itemReply(m.id, i, m.items![i].text, text);
      delete drafts[i];
    } catch (err) {
      delete replying[i];
      toast(String(err));
    }
  }
</script>

<div class="mt-2 divide-y divide-line/70 overflow-hidden rounded-lg border border-line bg-panel/50">
  {#each m.items ?? [] as w, i (i)}
    {@const sending = pending[i] ?? null}
    {@const typed = w.reply ?? replying[i] ?? null}
    <div class="px-2.5 py-1.5" data-item={i}>
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span class="min-w-0 flex-1 basis-36 text-[12px] leading-snug break-words {isOpen(w) ? '' : 'text-mute'}">{#if w.html}<span class="rich" use:enhance={refOpts(m.host)}>{@html w.html}</span>{:else}{w.text}{/if}</span>
        {#if w.answer}
          <!-- answered: the choice instead of the buttons -->
          <span class="flex shrink-0 items-center gap-0.5 text-[11.5px] text-accent" data-answer><Check size={11} strokeWidth={2.25} />{w.answer}</span>
        {:else if w.buttons.length}
          <span class="flex flex-wrap gap-1">
            {#each w.buttons as b (b)}
              {@const st = buttonState(w, b, sending, !!replying[i])}
              <button
                class="flex items-center gap-0.5 rounded-full border px-2 py-0.5 text-[11.5px] transition-colors
                  {st === 'chosen' ? 'border-accent bg-accent text-panel' : st === 'dim' ? 'border-line text-mute opacity-45' : 'border-line hover:border-accent/60 hover:text-accent'}"
                disabled={st !== 'idle'}
                onclick={() => tap(i, b)}
              >{#if st === 'chosen' && w.answer}<Check size={11} strokeWidth={2.25} />{/if}{b}{st === 'chosen' && !w.answer ? ' …' : ''}</button>
            {/each}
          </span>
        {/if}
      </div>
      {#if typed}
        <div class="mt-1 flex items-center gap-1 text-[11.5px]">
          <CornerDownRight size={11} class="shrink-0 text-mute" />
          <span class="min-w-0 flex-1 truncate text-mute">{typed}</span>
          <span class="flex shrink-0 items-center gap-0.5 text-accent">
            {#if w.reply}<Check size={11} strokeWidth={2.25} /> sent{:else}sending…{/if}
          </span>
        </div>
      {:else if itemReplyBox(w, sending, false)}
        <form
          class="mt-1 flex items-center gap-1 select-text"
          onsubmit={(ev) => {
            ev.preventDefault();
            reply(i);
          }}
        >
          <!-- 16px on phones: smaller inputs make iOS zoom in on focus (same as the composer) -->
          <input
            class="h-7 min-w-0 flex-1 rounded-full border border-line bg-panel px-2.5 text-[16px] outline-none placeholder:text-mute/70 focus:border-accent/60 md:text-[12px]"
            placeholder="Reply…"
            maxlength={REPLY_MAX}
            enterkeyhint="send"
            aria-label="Reply to: {w.text}"
            bind:value={drafts[i]}
          />
          <button
            type="submit"
            class="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent text-panel disabled:opacity-35"
            disabled={!drafts[i]?.trim()}
            aria-label="Send reply"
          ><ArrowUp size={14} /></button>
        </form>
      {/if}
    </div>
  {/each}
</div>
