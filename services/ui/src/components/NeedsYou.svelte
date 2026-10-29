<script lang="ts">
  import { ArrowUp, CalendarClock, CircleCheck, Hand, X } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { buttonState, canReply, dueOf, isOpen, needsYou, type NeedsEntry } from '../lib/status';
  import { store, toast } from '../lib/store.svelte';

  // "Waiting on you" items from every host, one card each, answered ones dimmed until the
  // assistant drops them from its status
  const entries = $derived(needsYou(store.hosts));
  const open = $derived(entries.filter((e) => isOpen(e.item)).length);
  const close = () => (store.needs = null);

  // per item key: label of a tap in flight (shows at once), reply draft, reply in flight
  let pending = $state<Record<string, string>>({});
  let drafts = $state<Record<string, string>>({});
  let replying = $state<Record<string, string>>({});

  async function tap(e: NeedsEntry, label: string) {
    if (pending[e.key] || e.item.answer) return;
    pending[e.key] = label;
    try {
      await api.statusTap(e.host, e.index, label, e.item.text);
    } catch (err) {
      delete pending[e.key];
      toast(String(err));
    }
  }

  async function reply(e: NeedsEntry) {
    const text = drafts[e.key]?.trim();
    if (!text || replying[e.key]) return;
    replying[e.key] = text;
    try {
      await api.statusReply(e.host, e.index, e.item.text, text);
      delete drafts[e.key];
    } catch (err) {
      delete replying[e.key];
      toast(String(err));
    }
  }
</script>

{#if store.needs}
  <div class="fixed inset-0 z-30" role="presentation" onclick={close}></div>
  <section
    class="fixed right-2 left-2 z-40 flex flex-col overflow-hidden rounded-xl border border-line bg-raised shadow-xl md:left-auto md:right-(--needs-right) md:w-[380px]"
    style="top: {store.needs.top}px; max-height: calc(100dvh - {store.needs.top}px - 12px); --needs-right: {store.needs.right}px"
    aria-label="Needs you"
  >
    <div class="flex items-center gap-2 border-b border-line px-3.5 py-2">
      <Hand size={13} strokeWidth={1.75} class="text-danger" />
      <span class="text-[11px] font-medium tracking-wide text-mute uppercase">Needs you</span>
      <span class="text-[10.5px] text-mute/70">{open ? `${open} open` : 'all clear'}</span>
      <button class="-mr-1 ml-auto rounded-md p-1 text-mute hover:bg-line/50" onclick={close} aria-label="Close"><X size={14} /></button>
    </div>

    <div class="scroll-thin min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain p-2.5">
      {#each entries as e (e.key)}
        {@const d = dueOf(e.item, store.now)}
        {@const w = e.item}
        {@const sending = pending[e.key] ?? null}
        {@const typed = w.reply ?? replying[e.key] ?? null}
        <article class="rounded-lg border border-line bg-panel/60 px-2.5 py-2 {isOpen(w) ? '' : 'opacity-70'}">
          <div class="mb-1 flex min-w-0 items-center gap-1.5 text-[10.5px] text-mute">
            <span
              class="flex size-4 shrink-0 items-center justify-center rounded bg-raised text-[8px] font-semibold text-accent uppercase ring-1 ring-line"
            >{e.host.slice(0, 2)}</span>
            <span class="truncate font-medium">{e.host}</span>
            {#if !e.online}<span class="shrink-0 opacity-70">· offline</span>{/if}
            {#if d.due}
              <span
                class="ml-auto flex max-w-[55%] min-w-0 shrink-0 items-center gap-1 rounded-full px-1.5 py-px
                  {d.over ? 'bg-danger/12 text-danger' : 'bg-busy/12 text-busy'}"
                title={d.over ? `Overdue: ${d.due}` : `Due ${d.due}`}
              >
                <CalendarClock size={10} class="shrink-0" /><span class="truncate">{d.due}</span>
              </span>
            {/if}
          </div>
          <div class="text-[12.5px] leading-snug break-words">{d.text}</div>
          {#if w.context}<div class="mt-0.5 text-[11px] leading-snug break-words text-mute">{w.context}</div>{/if}

          {#if w.buttons.length}
            <div class="mt-1.5 flex flex-wrap gap-1">
              {#each w.buttons as b (b)}
                {@const st = buttonState(w, b, sending, !!replying[e.key])}
                <button
                  class="rounded-full border px-2.5 py-0.5 text-[11.5px] transition-colors
                    {st === 'chosen' ? 'border-accent bg-accent text-panel' : st === 'dim' ? 'border-line text-mute opacity-45' : 'border-line hover:border-accent/60 hover:text-accent'}"
                  disabled={st !== 'idle'}
                  onclick={() => tap(e, b)}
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
              onsubmit={(ev) => {
                ev.preventDefault();
                reply(e);
              }}
            >
              <!-- 16px on phones: smaller inputs make iOS zoom in on focus (same as the composer) -->
              <input
                class="h-7 min-w-0 flex-1 rounded-full border border-line bg-panel px-2.5 text-[16px] outline-none placeholder:text-mute/70 focus:border-accent/60 md:text-[12px]"
                placeholder="Reply…"
                maxlength="1000"
                enterkeyhint="send"
                aria-label="Reply to: {w.text}"
                bind:value={drafts[e.key]}
              />
              <button
                type="submit"
                class="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent text-panel disabled:opacity-35"
                disabled={!drafts[e.key]?.trim()}
                aria-label="Send reply"
              ><ArrowUp size={14} /></button>
            </form>
          {/if}
        </article>
      {:else}
        <div class="flex flex-col items-center gap-1.5 px-4 py-6 text-center text-[12px] text-mute">
          <CircleCheck size={18} strokeWidth={1.75} class="text-idle" />
          Nothing needs you right now.
        </div>
      {/each}
    </div>
  </section>
{/if}
