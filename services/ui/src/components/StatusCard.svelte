<script lang="ts">
  import { ArrowUp, ChevronDown, Hourglass, Pin } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { buttonState, canReply } from '../lib/status';
  import { currentHost, toast } from '../lib/store.svelte';
  import { clock, enhance } from '../lib/util';

  let { bare = false }: { bare?: boolean } = $props();
  const host = $derived(currentHost());
  let open = $state(true);
  const waiting = $derived(host?.status_waiting ?? []);
  // label being sent per item ("<status_at>:<index>"), so the tap shows at once
  let pending = $state<Record<string, string>>({});

  async function tap(i: number, label: string) {
    if (!host) return;
    const key = `${host.status_at}:${i}`;
    if (pending[key] || waiting[i].answer) return;
    pending[key] = label;
    try {
      await api.statusTap(host.name, i, label, waiting[i].text);
    } catch (e) {
      delete pending[key];
      toast(String(e));
    }
  }

  // typed replies: draft and in-flight text per item
  let drafts = $state<Record<string, string>>({});
  let replying = $state<Record<string, string>>({});

  async function reply(i: number) {
    if (!host) return;
    const key = `${host.status_at}:${i}`;
    const text = drafts[key]?.trim();
    if (!text || replying[key]) return;
    replying[key] = text;
    try {
      await api.statusReply(host.name, i, waiting[i].text, text);
      delete drafts[key];
    } catch (e) {
      delete replying[key];
      toast(String(e));
    }
  }
</script>

{#if host && (host.status_html || waiting.length)}
  <div class={bare ? '' : 'mx-auto w-full max-w-3xl px-3 pt-3 md:px-6'}>
    <div class={bare ? '' : 'rounded-xl border border-line bg-raised/80 shadow-[0_1px_2px_rgba(0,0,0,0.03)]'}>
      <button class="flex w-full items-center gap-2 px-3.5 py-2 text-left" onclick={() => (open = !open)}>
        <Pin size={12} class="text-accent" />
        <span class="text-[11px] font-medium tracking-wide text-mute uppercase">Status</span>
        {#if host.status_at}<span class="text-[10.5px] text-mute/70">{clock(host.status_at)}</span>{/if}
        <ChevronDown size={13} class="ml-auto text-mute transition-transform {open ? 'rotate-180' : ''}" />
      </button>
      {#if open}
        <div class="max-h-[38vh] overflow-y-auto px-3.5 pb-3 text-[12.5px]">
          {#if host.status_html}
            <div class="rich" use:enhance>{@html host.status_html}</div>
          {/if}
          {#if waiting.length}
            <div class="mt-2 mb-1 flex items-center gap-1.5 font-semibold"><Hourglass size={12} class="text-busy" /> Waiting on you</div>
            <ul class="space-y-1.5">
              {#each waiting as w, i (`${host.status_at}:${i}`)}
                {@const key = `${host.status_at}:${i}`}
                {@const sending = pending[key] ?? null}
                {@const typed = w.reply ?? replying[key] ?? null}
                <li class="rounded-lg border border-line bg-panel/60 px-2.5 py-1.5">
                  <div class="text-[12px] leading-snug">{w.text}</div>
                  {#if w.buttons.length}
                    <div class="mt-1.5 flex flex-wrap gap-1">
                      {#each w.buttons as b (b)}
                        {@const st = buttonState(w, b, sending, !!replying[key])}
                        <button
                          class="rounded-full border px-2.5 py-0.5 text-[11.5px] transition-colors
                            {st === 'chosen' ? 'border-accent bg-accent text-panel' : st === 'dim' ? 'border-line text-mute opacity-45' : 'border-line hover:border-accent/60 hover:text-accent'}"
                          disabled={st !== 'idle'}
                          onclick={() => tap(i, b)}
                        >{b}{st === 'chosen' ? (w.answer ? ' ✓' : ' …') : ''}</button>
                      {/each}
                    </div>
                  {/if}
                  {#if typed}
                    <div class="mt-1.5 flex items-baseline gap-1.5 text-[11.5px]">
                      <span class="min-w-0 flex-1 truncate text-mute">↩ {typed}</span>
                      <span class="shrink-0 text-accent">{w.reply ? '✓ sent' : 'sending…'}</span>
                    </div>
                  {:else if canReply(w, sending, false)}
                    <form
                      class="mt-1.5 flex items-center gap-1"
                      onsubmit={(e) => {
                        e.preventDefault();
                        reply(i);
                      }}
                    >
                      <!-- 16px on phones: smaller inputs make iOS zoom in on focus (same as the composer) -->
                      <input
                        class="h-7 min-w-0 flex-1 rounded-full border border-line bg-panel px-2.5 text-[16px] outline-none placeholder:text-mute/70 focus:border-accent/60 md:text-[12px]"
                        placeholder="Reply…"
                        maxlength="1000"
                        enterkeyhint="send"
                        aria-label="Reply to: {w.text}"
                        bind:value={drafts[key]}
                      />
                      <button
                        type="submit"
                        class="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent text-panel disabled:opacity-35"
                        disabled={!drafts[key]?.trim()}
                        aria-label="Send reply"
                      ><ArrowUp size={14} /></button>
                    </form>
                  {/if}
                </li>
              {/each}
            </ul>
          {/if}
        </div>
      {/if}
    </div>
  </div>
{/if}
