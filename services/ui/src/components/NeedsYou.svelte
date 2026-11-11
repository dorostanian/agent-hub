<script lang="ts">
  import { Bell, CalendarClock, CheckCheck, ChevronRight, CircleCheck, Hand, Layers, X } from '@lucide/svelte';
  import { api } from '../lib/api';
  import {
    bell,
    bellOpen,
    bellTabs,
    bellTarget,
    bellTime,
    dueOf,
    inBellTab,
    isOpen,
    pickBellTab,
    type BellEntry,
    type NeedsEntry,
  } from '../lib/status';
  import { labelOf, openLink, store, toast } from '../lib/store.svelte';
  import type { Msg } from '../lib/types';
  import { plain, relTime } from '../lib/util';
  import MsgButtons from './MsgButtons.svelte';
  import MsgItems from './MsgItems.svelte';
  import WaitingAnswer from './WaitingAnswer.svelte';

  // dismiss: the action leaves the bell on every device (still answerable in the chat)
  let dismissing = $state<Record<number, boolean>>({});
  // dismissed waiting items, by entry key: hidden at once, the assistant is told to drop them
  let dropping = $state<Record<string, boolean>>({});

  // "Waiting on you" items and action messages (hub-notify --action) from every host, one card
  // each, soonest deadline first; answered waiting items dimmed until the assistant drops them
  // from its status, actions leave once done or past their deadline
  // dismissed actions and items hide at once, before the hub's update arrives
  const entries = $derived(
    bell(store.hosts, store.now).filter((e) => (e.kind === 'action' ? !dismissing[e.msg.id] : !dropping[e.key])),
  );
  const open = $derived(entries.filter(bellOpen).length);

  // one tab per assistant with cards, plus All; the last tab is kept per device
  const TAB_KEY = 'needs-tab';
  const saved = () => {
    try {
      return localStorage.getItem(TAB_KEY);
    } catch {
      return null;
    }
  };
  let chosen = $state<string | null>(saved());
  const tabs = $derived(bellTabs(entries));
  const tab = $derived(pickBellTab(chosen, tabs));
  const shown = $derived(inBellTab(entries, tab));
  function pick(t: string) {
    chosen = t;
    try {
      localStorage.setItem(TAB_KEY, t);
    } catch {
      /* private mode */
    }
  }
  const tabCls = (on: boolean) =>
    'flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] select-none transition-colors ' +
    (on ? 'border-accent/40 bg-accent-soft text-ink' : 'border-line/70 text-mute hover:bg-line/40 hover:text-ink');
  const countCls = (n: number) =>
    'min-w-[15px] rounded-full px-1 text-center text-[9.5px] leading-[14px] font-semibold tabular-nums ' +
    (n ? 'bg-danger/15 text-danger' : 'bg-line/60 text-mute');

  // Dismiss all acts on the open tab only
  const actionIds = $derived(shown.flatMap((e) => (e.kind === 'action' ? [e.msg.id] : [])));
  const close = () => (store.needs = null);

  const flat = (m: Msg) => (m.buttons ?? []).flat();
  // no buttons, list, form or items: an alert, done once opened from here
  const alertOnly = (m: Msg) => !flat(m).length && !m.select && !m.form && !m.items?.length;

  // a card's title opens its chat at the message the card is about (bellTarget), highlighted
  function jump(e: BellEntry<Msg>) {
    const id = bellTarget(e);
    if (!id) return;
    close();
    openLink(`/?host=${encodeURIComponent(e.host)}#m${id}`);
    if (e.kind === 'action' && alertOnly(e.msg)) api.actionDone(e.msg.id).catch((err) => toast(String(err)));
  }

  async function dismiss(ids: number[]) {
    ids = ids.filter((id) => !dismissing[id]);
    ids.forEach((id) => (dismissing[id] = true));
    const res = await Promise.allSettled(ids.map((id) => api.actionDone(id)));
    res.forEach((r, i) => {
      if (r.status === 'rejected') {
        delete dismissing[ids[i]];
        toast(String(r.reason));
      }
    });
  }

  async function drop(e: NeedsEntry) {
    if (dropping[e.key]) return;
    dropping[e.key] = true;
    try {
      await api.statusDismiss(e.host, e.index, e.item.text);
    } catch (err) {
      delete dropping[e.key];
      toast(String(err));
    }
  }
</script>

{#snippet time(e: BellEntry<Msg>)}
  {@const at = bellTime(e)}
  {#if at}<time class="shrink-0 tabular-nums opacity-80" datetime={at} title={new Date(at).toLocaleString()}>{relTime(at, store.minute)}</time>{/if}
{/snippet}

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
      {#if actionIds.length > 1}
        <button
          class="ml-auto flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10.5px] text-mute hover:bg-line/50 hover:text-ink"
          title={tab === 'all' ? 'Dismiss every action message' : `Dismiss every action message from ${tab}`}
          onclick={() => dismiss(actionIds)}
        ><CheckCheck size={12} /> Dismiss all</button>
      {/if}
      <button class="-mr-1 {actionIds.length > 1 ? '' : 'ml-auto'} rounded-md p-1 text-mute hover:bg-line/50" onclick={close} aria-label="Close"><X size={14} /></button>
    </div>

    {#if tabs.length}
      <nav class="no-scrollbar flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line/70 px-2.5 py-1.5" aria-label="Assistants">
        <button class={tabCls(tab === 'all')} aria-current={tab === 'all' ? 'page' : undefined} onclick={() => pick('all')} title="Every assistant">
          <Layers size={11} class="shrink-0" /> All <span class={countCls(open)}>{open}</span>
        </button>
        {#each tabs as t (t.host)}
          <button
            class={tabCls(tab === t.host)}
            aria-current={tab === t.host ? 'page' : undefined}
            onclick={() => pick(t.host)}
            title="{labelOf(t.host)}: {t.open} open"
            data-needs-tab={t.host}
          >
            <span
              class="flex size-3.5 shrink-0 items-center justify-center rounded bg-raised text-[7.5px] font-semibold text-accent uppercase ring-1 ring-line"
            >{labelOf(t.host).slice(0, 2)}</span>
            <span class="max-w-[110px] truncate">{labelOf(t.host)}</span>
            <span class={countCls(t.open)}>{t.open}</span>
          </button>
        {/each}
      </nav>
    {/if}

    <div class="scroll-thin min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain p-2.5">
      {#each shown as e (e.key)}
        {#if e.kind === 'action'}
        {@const m = e.msg}
        {@const d = dueOf({ text: '', buttons: [], answer: null, due: m.due }, store.now)}
        <article class="rounded-lg border border-l-2 border-line border-l-busy bg-panel/60 px-2.5 py-2">
          <div class="mb-1 flex min-w-0 items-center gap-1.5 text-[10.5px] text-mute">
            <span
              class="flex size-4 shrink-0 items-center justify-center rounded bg-raised text-[8px] font-semibold text-accent uppercase ring-1 ring-line"
            >{labelOf(e.host).slice(0, 2)}</span>
            <span class="truncate font-medium">{labelOf(e.host)}</span>
            {#if !e.online}<span class="shrink-0 opacity-70">· offline</span>{/if}
            <Bell size={10} class="shrink-0 text-busy" aria-label="Action" />
            {@render time(e)}
            {#if d.due}
              <span class="ml-auto flex shrink-0 items-center gap-1 rounded-full bg-busy/12 px-1.5 py-px text-busy" title="Due {d.due}">
                <CalendarClock size={10} class="shrink-0" /><span class="truncate">{d.due}</span>
              </span>
            {/if}
            <button
              class="-my-0.5 -mr-1 shrink-0 rounded p-0.5 text-mute/70 hover:bg-line/50 hover:text-ink {d.due ? '' : 'ml-auto'}"
              title="Dismiss"
              aria-label="Dismiss"
              onclick={() => dismiss([m.id])}
            ><X size={12} /></button>
          </div>
          <button
            class="flex w-full items-start gap-1 text-left text-[12.5px] leading-snug break-words hover:text-accent"
            title={alertOnly(m) ? 'Open in chat (marks it seen)' : 'Open in chat'}
            onclick={() => jump(e)}
          >
            <span class="line-clamp-3 min-w-0 flex-1">{plain(m.html) || m.text}</span>
            <ChevronRight size={13} class="mt-px shrink-0 text-mute" />
          </button>
          <!-- the message's own buttons and items, answered right here like in the chat -->
          <MsgButtons {m} />
          {#if m.items?.length}<MsgItems {m} />{/if}
        </article>
        {:else}
        {@const d = dueOf(e.item, store.now)}
        {@const w = e.item}
        {@const to = bellTarget(e)}
        <article class="rounded-lg border border-line bg-panel/60 px-2.5 py-2 {isOpen(w) ? '' : 'opacity-70'}">
          <div class="mb-1 flex min-w-0 items-center gap-1.5 text-[10.5px] text-mute">
            <span
              class="flex size-4 shrink-0 items-center justify-center rounded bg-raised text-[8px] font-semibold text-accent uppercase ring-1 ring-line"
            >{labelOf(e.host).slice(0, 2)}</span>
            <span class="truncate font-medium">{labelOf(e.host)}</span>
            {#if !e.online}<span class="shrink-0 opacity-70">· offline</span>{/if}
            {@render time(e)}
            {#if d.due}
              <span
                class="ml-auto flex max-w-[55%] min-w-0 shrink-0 items-center gap-1 rounded-full px-1.5 py-px
                  {d.over ? 'bg-danger/12 text-danger' : 'bg-busy/12 text-busy'}"
                title={d.over ? `Overdue: ${d.due}` : `Due ${d.due}`}
              >
                <CalendarClock size={10} class="shrink-0" /><span class="truncate">{d.due}</span>
              </span>
            {/if}
            <button
              class="-my-0.5 -mr-1 shrink-0 rounded p-0.5 text-mute/70 hover:bg-line/50 hover:text-ink {d.due ? '' : 'ml-auto'}"
              title="Dismiss (tells {labelOf(e.host)})"
              aria-label="Dismiss"
              onclick={() => drop(e)}
            ><X size={12} /></button>
          </div>
          {#if to}
            <button
              class="flex w-full items-start gap-1 text-left text-[12.5px] leading-snug break-words hover:text-accent"
              title="Open in chat"
              onclick={() => jump(e)}
            >
              <span class="min-w-0 flex-1">{d.text}</span>
              <ChevronRight size={13} class="mt-px shrink-0 text-mute" />
            </button>
          {:else}
            <div class="text-[12.5px] leading-snug break-words">{d.text}</div>
          {/if}
          {#if w.context}<div class="mt-0.5 text-[11px] leading-snug break-words text-mute">{w.context}</div>{/if}

          <WaitingAnswer {e} />
        </article>
        {/if}
      {:else}
        <div class="flex flex-col items-center gap-1.5 px-4 py-6 text-center text-[12px] text-mute">
          <CircleCheck size={18} strokeWidth={1.75} class="text-idle" />
          Nothing needs you right now.
        </div>
      {/each}
    </div>
  </section>
{/if}
