<script lang="ts">
  import { tick } from 'svelte';
  import { ArrowLeft, Check, ChevronRight, Inbox, MessagesSquare, Plus } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { ICONS, closeMenu, itemsFor, menu } from '../lib/menu.svelte';
  import { LABELS, forwardText, mergeAnswers, messageText, msgRef, nextAnswer, placeMenu, type Answer, type MenuAction } from '../lib/msgmenu';
  import { answersTo } from '../lib/receipts';
  import { oneRow } from '../lib/rowdelete';
  import { hostLabel } from '../lib/sidebar';
  import { addPin, goToMessage, moveMessage, newThread, select, store, toast, viewOf } from '../lib/store.svelte';
  import { clock, copy } from '../lib/util';
  import { toggleRead } from '../lib/player.svelte';

  // one menu for every bubble: a popover at the pointer on desktop, a bottom sheet on touch
  const o = $derived(menu.open);
  const others = $derived(o ? store.hosts.filter((h) => h.name !== o.m.host) : []);
  // "Go to answer" on the user's own message: its assistant replies in the open tab, and in a
  // thread tab also the ones the hub knows in other threads
  const own = $derived(!!o && o.m.id > 0 && o.m.direction === 'in' && o.m.kind !== 'peer');
  let fetched = $state<{ id: number; list: Answer[] } | null>(null);
  $effect(() => {
    if (!o || !own || viewOf(o.m.host) === 'all') return;
    const id = o.m.id;
    api.replies(id).then((list) => (fetched = { id, list })).catch(() => {});
  });
  const answers = $derived(
    o && own ? mergeAnswers(answersTo(store.messages[o.m.host] ?? [], o.m.id), fetched?.id === o.m.id ? fetched.list : []) : [],
  );
  const nextAt = $derived(o ? nextAnswer(menu.answerAt, o.m.id, answers.length) : 0);
  const items = $derived(o ? itemsFor(o.m, others.length, answers.length) : []);
  const threads = $derived(o ? (store.threads[o.m.host] ?? []) : []);
  let step = $state<'main' | 'forward' | 'move'>('main');
  // "New thread…" in the move step: the title being typed (null = not open)
  let title = $state<string | null>(null);
  let el: HTMLElement | undefined = $state();
  let pos = $state({ left: 0, top: 0 });

  // new menu: back to the main list
  $effect.pre(() => {
    void menu.open;
    step = 'main';
    title = null;
  });

  // place the popover inside the viewport, then focus the first item (arrow keys move on)
  $effect(() => {
    void step;
    if (!o || !el) return;
    if (!o.sheet) {
      const r = el.getBoundingClientRect();
      pos = placeMenu(o.x, o.y, r.width, r.height, innerWidth, innerHeight);
    }
    el.querySelector<HTMLElement>('[role=menuitem]')?.focus({ preventScroll: true });
  });

  // popover: a press anywhere else closes it and still goes through (right-click another bubble)
  $effect(() => {
    if (!o || o.sheet) return;
    const away = (e: PointerEvent) => !el?.contains(e.target as Node) && closeMenu();
    window.addEventListener('pointerdown', away, true);
    return () => window.removeEventListener('pointerdown', away, true);
  });

  function onKey(e: KeyboardEvent) {
    if (!o) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      if (title !== null) title = null;
      else if (step !== 'main') step = 'main';
      else closeMenu();
      return;
    }
    // typing a new thread title: keys stay in the box
    if (!el?.contains(document.activeElement) || document.activeElement?.tagName === 'INPUT') return;
    const list = [...el.querySelectorAll<HTMLElement>('[role=menuitem]')];
    const i = list.indexOf(document.activeElement as HTMLElement);
    const n = list.length;
    const to = (j: number) => {
      e.preventDefault();
      list[(j + n) % n]?.focus();
    };
    if (e.key === 'ArrowDown') to(i + 1);
    else if (e.key === 'ArrowUp') to(i - 1);
    else if (e.key === 'Home') to(0);
    else if (e.key === 'End') to(n - 1);
    else if (e.key === 'ArrowLeft' && step !== 'main' && title === null) step = 'main';
    else if (e.key === 'Tab') {
      e.preventDefault();
      closeMenu();
    }
  }

  async function run(a: MenuAction) {
    if (!o) return;
    const m = o.m;
    const text = messageText(m);
    if (a === 'forward' || a === 'move') {
      step = a;
      return;
    }
    const answer = answers[nextAt];
    if (a === 'answer' && answer) menu.answerAt = { id: m.id, i: nextAt };
    closeMenu();
    if (a === 'answer' && answer) goToMessage(m.host, answer.id, answer.thread_id);
    else if (a === 'reply') {
      store.replyTo = m;
      document.getElementById('composer-input')?.focus();
    } else if (a === 'copy') toast((await copy(text)) ? 'Copied' : 'Copy needs https');
    else if (a === 'copy-id') {
      const id = msgRef(m);
      toast((await copy(id)) ? `Copied ${id}` : 'Copy needs https');
    } else if (a === 'speak') toggleRead(m);
    else if (a === 'delete') store.rowDelete = oneRow(m.host, m);
    else if (a === 'pin' && m.thread_id) {
      // a new last pin: the open thread shows the first one, so a toast says where it went
      const t = await addPin(m.host, m.thread_id, { message_id: m.id });
      const n = t?.pins?.length ?? 0;
      if (t && viewOf(m.host) !== m.thread_id) toast(`Pinned to ${t.title}`);
      else if (n > 1) toast(`Added as pin ${n}`);
    }
    else if (a === 'select') {
      menu.selecting = m.id;
      await tick();
      const node = document.querySelector(`#m${m.id} [data-msg-text]`);
      if (node) getSelection()?.selectAllChildren(node);
      toast('Drag to adjust, tap outside when done');
    }
  }

  function forward(host: string) {
    if (!o) return;
    const draft = forwardText(o.m, o.m.host);
    closeMenu();
    select(host);
    menu.draft = draft;
  }

  function moveTo(thread: number | null) {
    if (!o) return;
    const m = o.m;
    closeMenu();
    if ((m.thread_id ?? null) !== thread) moveMessage(m, thread);
  }

  async function moveToNew() {
    if (!o || !title?.trim()) return;
    const m = o.m;
    closeMenu();
    const t = await newThread(title, false);
    if (t) moveMessage(m, t.id);
  }

  const row = $derived(
    o?.sheet
      ? 'flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-[13px] outline-none hover:bg-line/40 focus-visible:bg-line/50 active:bg-line/60'
      : 'flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-[12px] outline-none hover:bg-line/40 focus-visible:bg-line/50',
  );
  const size = $derived(o?.sheet ? 16 : 14);
</script>

<svelte:window onkeydown={onKey} />

{#if o && items.length}
  {#if o.sheet}
    <div class="fixed inset-0 z-[64] bg-black/25" role="presentation" onclick={closeMenu} oncontextmenu={(e) => e.preventDefault()}></div>
  {/if}
  <div
    bind:this={el}
    role="menu"
    tabindex="-1"
    aria-label="Message actions"
    class={o.sheet
      ? 'fixed inset-x-0 bottom-0 z-[65] max-h-[75dvh] overflow-y-auto overscroll-contain rounded-t-2xl border-t border-line bg-raised px-2 pt-1.5 pb-[max(env(safe-area-inset-bottom),0.75rem)] shadow-2xl'
      : 'fixed z-[65] max-h-[70vh] w-56 overflow-y-auto rounded-xl border border-line bg-raised p-1 shadow-lg'}
    style={o.sheet ? undefined : `left: ${pos.left}px; top: ${pos.top}px`}
    oncontextmenu={(e) => e.preventDefault()}
  >
    {#if o.sheet}
      {@const preview = messageText(o.m)}
      <div class="mx-auto mb-2 h-1 w-9 rounded-full bg-line"></div>
      {#if preview}
        <p class="mx-3 mb-1.5 line-clamp-2 text-[12px] text-mute">{preview}</p>
      {/if}
    {/if}
    <div class="flex items-center gap-1.5 px-2.5 pt-0.5 pb-1 text-[10.5px] text-mute/80 {o.sheet ? 'px-3' : ''}">
      {#if step !== 'main'}
        <button class="-ml-1 rounded p-0.5 hover:bg-line/50 hover:text-ink" onclick={() => (step = 'main')} aria-label="Back"><ArrowLeft size={12} /></button>
        <span class="font-medium tracking-wide uppercase">{step === 'forward' ? 'Forward to' : 'Move to'}</span>
      {:else}
        <span class="font-mono">#{msgRef(o.m)}</span>
        <span>· {clock(o.m.created_at)}</span>
      {/if}
    </div>

    {#if step === 'main'}
      {#each items as a (a)}
        {@const I = ICONS[a]}
        <button role="menuitem" class={row} onclick={() => run(a)}>
          <I size={size} strokeWidth={1.75} class="shrink-0 text-mute" />
          <span class="flex-1">{LABELS[a]}</span>
          {#if a === 'answer' && answers.length > 1}<span class="text-[10.5px] text-mute tabular-nums">{nextAt + 1}/{answers.length}</span>{/if}
          {#if a === 'forward' || a === 'move'}<ChevronRight size={size - 2} class="text-mute/70" />{/if}
        </button>
      {/each}
    {:else if step === 'move'}
      <!-- the Inbox first (null: the hub's Inbox, also when it has none yet), then the topics -->
      <button role="menuitem" class={row} onclick={() => moveTo(null)}>
        <Inbox size={size} strokeWidth={1.75} class="shrink-0 text-mute" />
        <span class="flex-1">Inbox</span>
        {#if !o.m.thread_id || threads.some((t) => t.inbox && t.id === o.m.thread_id)}<Check size={size - 2} class="text-accent" />{/if}
      </button>
      {#each threads.filter((t) => !t.inbox) as t (t.id)}
        <button role="menuitem" class={row} onclick={() => moveTo(t.id)}>
          <MessagesSquare size={size} strokeWidth={1.75} class="shrink-0 text-mute" />
          <span class="min-w-0 flex-1 truncate">{t.title}</span>
          {#if o.m.thread_id === t.id}<Check size={size - 2} class="text-accent" />{/if}
        </button>
      {/each}
      {#if title === null}
        <button role="menuitem" class={row} onclick={() => (title = '')}>
          <Plus size={size} strokeWidth={1.75} class="shrink-0 text-mute" />
          <span class="flex-1">New thread…</span>
        </button>
      {:else}
        <form class="flex items-center gap-1.5 px-1.5 py-1" onsubmit={(e) => (e.preventDefault(), moveToNew())}>
          <!-- svelte-ignore a11y_autofocus -->
          <input
            bind:value={title}
            autofocus
            maxlength="60"
            placeholder="Thread title"
            class="min-w-0 flex-1 rounded-md border border-line bg-panel px-2 py-1 text-[16px] outline-none focus:border-accent/50 md:text-[12px]"
          />
          <button class="rounded-md bg-accent px-2 py-1 text-[11.5px] text-panel disabled:opacity-40" disabled={!title.trim()}>Move</button>
        </form>
      {/if}
      <p class="px-2.5 pt-1 pb-1.5 text-[10.5px] text-mute/80 {o.sheet ? 'px-3' : ''}">Replies in the same thread move along.</p>
    {:else}
      {#each others as h (h.name)}
        <button role="menuitem" class={row} onclick={() => forward(h.name)}>
          <span class="size-1.5 shrink-0 rounded-full {h.online ? 'bg-idle' : 'bg-mute/40'}"></span>
          <span class="min-w-0 flex-1 truncate">
            {hostLabel(h)}
            {#if h.description}<span class="ml-1 text-[11px] text-mute">· {h.description}</span>{/if}
          </span>
        </button>
      {/each}
      <p class="px-2.5 pt-1 pb-1.5 text-[10.5px] text-mute/80 {o.sheet ? 'px-3' : ''}">Opens that chat with the message quoted. Nothing is sent until you press send.</p>
    {/if}
  </div>
{/if}
