<script lang="ts">
  import { Bell, CalendarClock, Check, ChevronDown, ChevronRight, ChevronUp, Hand, Hourglass, X } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { bell, bellTarget, bellTime, dueOf, type BellEntry } from '../lib/status';
  import { escCollapses, needLabel, stickyCards, stickyExpanded, threadNeeds, type EscFrom, type Sticky } from '../lib/sticky';
  import { menu } from '../lib/menu.svelte';
  import { currentHost, labelOf, openLink, store, toast, viewOf } from '../lib/store.svelte';
  import type { Msg } from '../lib/types';
  import { plain, relTime } from '../lib/util';
  import MsgButtons from './MsgButtons.svelte';
  import MsgItems from './MsgItems.svelte';
  import WaitingAnswer from './WaitingAnswer.svelte';

  // what the open tab needs from the user, pinned above the status line: the bell's action
  // messages and waiting items of this thread, answered right here; an answered card shows its
  // answer a few seconds, then goes; nothing open, no strip
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const tab = $derived(host ? `${host.name}:${view}` : '');
  // dismissed here: hidden at once, before the hub's update
  let hidden = $state<Record<string, boolean>>({});
  const threadOf = (id: number) => (host ? store.messages[host.name]?.find((m) => m.id === id)?.thread_id : undefined);
  const here = $derived(
    host ? threadNeeds(bell(store.hosts, store.now), host.name, view, threadOf).filter((e) => !hidden[e.key]) : [],
  );

  // the cards shown last time, so open ones keep their place and answered ones linger
  let last: Sticky<BellEntry<Msg>>[] = [];
  let lastTab = '';
  const cards = $derived.by(() => {
    if (lastTab !== tab) [last, lastTab] = [[], tab];
    return (last = stickyCards(last, here, store.now).filter((x) => !hidden[x.e.key]));
  });
  const open = $derived(cards.filter((x) => x.answeredAt === null).length);

  // collapsed to the "N need you" bar when many are open; a tap toggles, another tab starts fresh
  let toggled = $state<boolean | null>(null);
  $effect(() => {
    void tab;
    toggled = null;
  });
  const expanded = $derived(stickyExpanded(open, toggled));
  const first = $derived(cards.find((x) => x.answeredAt === null) ?? cards[0]);

  // an action's live copy from the chat (answered there or here), else the bell's
  const live = (m: Msg) => (host && store.messages[host.name]?.find((x) => x.id === m.id)) || m;
  const flat = (m: Msg) => (m.buttons ?? []).flat();
  const alertOnly = (m: Msg) => !flat(m).length && !m.select && !m.form && !m.items?.length;
  const textOf = (e: BellEntry<Msg>) => (e.kind === 'action' ? plain(e.msg.html) || e.msg.text : e.item.text);

  function jump(e: BellEntry<Msg>) {
    const id = bellTarget(e);
    if (!id) return;
    openLink(`/?host=${encodeURIComponent(e.host)}#m${id}`);
    if (e.kind === 'action' && alertOnly(e.msg)) api.actionDone(e.msg.id).catch((err) => toast(String(err)));
  }

  // Escape collapses the open strip to its bar. Capture phase, so the state is read before
  // other handlers act (the composer clears its text, App closes panels); the collapse waits
  // until the key is handled, so one another handler swallowed (recorder, menu) is left alone
  function escFrom(t: HTMLElement): EscFrom {
    if (!/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && !t.isContentEditable) return 'none';
    if (t.id === 'composer-input' && !(t as HTMLTextAreaElement).value && !store.replyTo) return 'composer';
    return 'field';
  }
  function onKey(e: KeyboardEvent) {
    if (e.key !== 'Escape' || !expanded || !host || !cards.length) return;
    const overlay =
      !!(store.palette || store.search || store.help || store.settings || store.agent || store.sidebar || store.needs || menu.open) ||
      !!document.querySelector('[aria-modal="true"]');
    const from = escFrom(e.target as HTMLElement);
    if (!escCollapses(true, overlay, from)) return;
    setTimeout(() => escCollapses(expanded, false, from, e.defaultPrevented) && (toggled = false));
  }

  async function dismiss(e: BellEntry<Msg>) {
    if (hidden[e.key]) return;
    hidden[e.key] = true;
    try {
      if (e.kind === 'action') await api.actionDone(e.msg.id);
      else await api.statusDismiss(e.host, e.index, e.item.text);
    } catch (err) {
      delete hidden[e.key];
      toast(String(err));
    }
  }
</script>

<svelte:window onkeydowncapture={onKey} />

{#snippet meta(x: Sticky<BellEntry<Msg>>)}
  {@const e = x.e}
  {@const at = bellTime(e)}
  {@const d = e.kind === 'action' ? dueOf({ text: '', buttons: [], answer: null, due: e.msg.due }, store.now) : dueOf(e.item, store.now)}
  <div class="mb-0.5 flex min-w-0 items-center gap-1.5 text-[10.5px] text-mute">
    {#if e.kind === 'action'}<Bell size={10} class="shrink-0 text-busy" aria-label="Action" />{:else}<Hourglass size={10} class="shrink-0 text-busy" aria-label="Waiting on you" />{/if}
    {#if at}<time class="shrink-0 tabular-nums opacity-80" datetime={at} title={new Date(at).toLocaleString()}>{relTime(at, store.minute)}</time>{/if}
    {#if x.answeredAt !== null}
      <span class="ml-auto flex shrink-0 items-center gap-0.5 text-accent" data-answered><Check size={11} strokeWidth={2.25} />Answered</span>
    {:else}
      {#if d.due}
        <span
          class="ml-auto flex max-w-[55%] min-w-0 shrink-0 items-center gap-1 rounded-full px-1.5 py-px {d.over ? 'bg-danger/12 text-danger' : 'bg-busy/12 text-busy'}"
          title={d.over ? `Overdue: ${d.due}` : `Due ${d.due}`}
        ><CalendarClock size={10} class="shrink-0" /><span class="truncate">{d.due}</span></span>
      {/if}
      <button
        class="-my-0.5 -mr-1 shrink-0 rounded p-0.5 text-mute/70 hover:bg-line/50 hover:text-ink {d.due ? '' : 'ml-auto'}"
        title={e.kind === 'action' ? 'Dismiss' : `Dismiss (tells ${labelOf(e.host)})`}
        aria-label="Dismiss"
        onclick={() => dismiss(e)}
      ><X size={12} /></button>
    {/if}
  </div>
{/snippet}

{#if host && cards.length}
  <div class="shrink-0 px-3 pt-1 md:px-6" data-thread-needs>
    <section
      class="mx-auto max-w-3xl overflow-hidden rounded-xl border border-l-2 border-line border-l-busy/70 bg-raised/90 shadow-sm"
      aria-label="Needs you in this thread"
    >
      <button
        class="flex h-7 w-full min-w-0 items-center gap-1.5 px-2.5 text-left text-[11px] text-mute hover:text-ink"
        onclick={() => (toggled = !expanded)}
        aria-expanded={expanded}
      >
        {#if open}<Hand size={12} strokeWidth={1.75} class="shrink-0 text-danger/80" />{:else}<Check size={12} strokeWidth={2} class="shrink-0 text-accent" />{/if}
        <span class="shrink-0 font-medium text-ink/85">{open ? needLabel(open) : 'All answered'}</span>
        {#if !expanded && first}<span class="min-w-0 truncate opacity-80">· {textOf(first.e)}</span>{/if}
        {#if expanded}<ChevronDown size={12} class="ml-auto shrink-0" />{:else}<ChevronUp size={12} class="ml-auto shrink-0" />{/if}
      </button>
      {#if expanded}
        <div class="scroll-thin max-h-[38dvh] space-y-1.5 overflow-y-auto overscroll-contain border-t border-line/70 p-1.5 md:max-h-[40vh]">
          {#each cards as x (x.key)}
            {@const e = x.e}
            <article class="rounded-lg border border-line/80 bg-panel/60 px-2.5 py-1.5 transition-opacity {x.answeredAt !== null ? 'opacity-70' : ''}" data-sticky={x.key}>
              {@render meta(x)}
              {#if e.kind === 'action'}
                {@const m = live(e.msg)}
                <button
                  class="flex w-full items-start gap-1 text-left text-[12px] leading-snug break-words hover:text-accent"
                  title={alertOnly(m) ? 'Show in chat (marks it seen)' : 'Show in chat'}
                  onclick={() => jump(e)}
                >
                  <span class="line-clamp-3 min-w-0 flex-1">{plain(m.html) || m.text}</span>
                  <ChevronRight size={12} class="mt-px shrink-0 text-mute" />
                </button>
                <MsgButtons {m} />
                {#if m.items?.length}<MsgItems {m} />{/if}
              {:else}
                {@const d = dueOf(e.item, store.now)}
                {#if bellTarget(e)}
                  <button class="flex w-full items-start gap-1 text-left text-[12px] leading-snug break-words hover:text-accent" title="Show in chat" onclick={() => jump(e)}>
                    <span class="min-w-0 flex-1">{d.text}</span>
                    <ChevronRight size={12} class="mt-px shrink-0 text-mute" />
                  </button>
                {:else}
                  <div class="text-[12px] leading-snug break-words">{d.text}</div>
                {/if}
                {#if e.item.context}<div class="mt-0.5 text-[11px] leading-snug break-words text-mute">{e.item.context}</div>{/if}
                <WaitingAnswer {e} />
              {/if}
            </article>
          {/each}
        </div>
      {/if}
    </section>
  </div>
{/if}
