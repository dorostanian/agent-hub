<script lang="ts">
  import { Bell, Bot, Check, ChevronUp, Clock, Copy, CornerDownRight, Download, Ellipsis, Eye, FileText, Hash, LoaderCircle, Reply, Square, Trash2, TriangleAlert, Volume2 } from '@lucide/svelte';
  import { itemsFor, menu, openMenu } from '../lib/menu.svelte';
  import { reading, toggleRead } from '../lib/player.svelte';
  import { peerPreview } from '../lib/msgmenu';
  import { RECEIPTS, receipt, shownReactions } from '../lib/receipts';
  import { answeredItem, cardKind, dueOf, msgAnswered } from '../lib/status';
  import { answer, isTouch, jumpToMessage, refOpts, setView, store, threadTitle, viewOf } from '../lib/store.svelte';
  import { workerHue, workerName } from '../lib/worker';
  import { oneRow } from '../lib/rowdelete';
  import type { Msg } from '../lib/types';
  import { clock, copy, enhance, fileSize, longpress, plain, relTime, swipe } from '../lib/util';
  import { fileKind } from '../lib/media';
  import { layout } from '../lib/rich';
  import { msgTap, openui, openuiBlocks } from '../lib/openui.svelte';
  import FormView from './FormView.svelte';
  import MsgButtons from './MsgButtons.svelte';
  import MsgItems from './MsgItems.svelte';
  import Viewer from './Viewer.svelte';

  let {
    m,
    quoted,
    answered = false,
    replied = false,
    cont = false,
  }: { m: Msg; quoted?: Msg; answered?: boolean; replied?: boolean; cont?: boolean } = $props();
  // assistant-to-assistant messages sit on the left in both chats: never the user's own
  const peer = $derived(m.kind === 'peer');
  const mine = $derived(m.direction === 'in' && !peer);
  // OpenUI cards and Buttons with an action: a tap answers this message like a button
  const tap = msgTap(() => m, (msg, action) => answer(msg, 'openui', action));
  // peer messages start as a one-line row; a tap expands, a tap on the bubble folds it again
  let open = $state(false);
  const peerWho = $derived(m.direction === 'in' ? `from ${m.peer}` : `to ${m.peer}`);
  function fold(e: MouseEvent) {
    if (!peer || selecting) return;
    if ((e.target as HTMLElement).closest('a, button, audio, img, input, textarea, select, label')) return;
    const sel = getSelection();
    if (sel && !sel.isCollapsed && root?.contains(sel.anchorNode)) return;
    open = false;
  }
  const chosen = $derived(m.answer?.value);
  // assistant cards: an action (amber edge, bell badge) or an inline question (soft grey,
  // dimmed once answered)
  const card = $derived(mine || peer ? 'plain' : cardKind(m));
  const done = $derived(card !== 'plain' && msgAnswered(m, replied));
  // an item answer quotes the item it answers, not the whole message
  const quotedItem = $derived(answeredItem(m, quoted));
  const due = $derived(m.due ? dueOf({ text: '', buttons: [], answer: null, due: m.due }, store.now).due : null);
  const readingThis = $derived(reading.id === m.id && reading.phase !== 'idle');
  const rc = $derived(receipt(m, answered));
  const body = $derived(layout(m.html));
  let picks = $state<string[]>([]);
  let viewing = $state<{ url: string; name: string; kind: 'image' | 'pdf' } | null>(null);
  // attached images and PDFs open in the viewer; an image this browser cannot show (HEIC outside
  // Safari) falls back to a download chip
  let broken = $state<string[]>([]);
  const kindOf = (url: string) => (broken.includes(url) ? 'file' : fileKind(url));
  const shots = $derived((m.files ?? []).filter((f) => kindOf(f.url) === 'image'));
  const docs = $derived((m.files ?? []).filter((f) => kindOf(f.url) !== 'image'));
  let root: HTMLDivElement | undefined = $state();

  // message menu: right-click (desktop), long-press (touch) or the ⋯ button (keyboard)
  const selecting = $derived(menu.selecting === m.id);
  const hasMenu = () => itemsFor(m, store.hosts.filter((h) => h.name !== m.host).length).length > 0;
  function onContext(e: MouseEvent) {
    if (selecting) return; // native menu while selecting text
    const touch = (e as PointerEvent).pointerType === 'touch';
    const t = e.target as HTMLElement;
    const sel = getSelection();
    const selected = !!sel && !sel.isCollapsed && !!root?.contains(sel.anchorNode);
    // links, media, fields and selected text keep the browser's own menu (open link, copy selection)
    if (!touch && (t.closest('a, img, audio, input, textarea, select') || selected)) return;
    if (!hasMenu()) return;
    e.preventDefault();
    if (menu.open?.m.id !== m.id) openMenu(m, e.clientX, e.clientY, touch || isTouch());
  }
  function hold(e: PointerEvent) {
    if (hasMenu()) openMenu(m, e.clientX, e.clientY, true);
  }
  function more(e: MouseEvent) {
    const b = e.currentTarget as HTMLElement;
    const r = b.getBoundingClientRect();
    openMenu(m, r.left, r.bottom + 4, isTouch(), b);
  }
  // "Select text": the bubble stays selectable until a press lands outside it
  $effect(() => {
    if (!selecting) return;
    const away = (e: PointerEvent) => {
      if (!root?.contains(e.target as Node)) menu.selecting = null;
    };
    window.addEventListener('pointerdown', away, true);
    return () => window.removeEventListener('pointerdown', away, true);
  });

  // swipe right to reply (touch)
  const THRESHOLD = 60;
  let dx = $state(0);
  let dragging = $state(false);
  let buzzed = false;
  const swipeOpts = {
    move(d: number) {
      if (selecting) return; // the finger is moving selection handles
      dragging = true;
      dx = d;
      if (d >= THRESHOLD && !buzzed) {
        buzzed = true;
        navigator.vibrate?.(8);
      } else if (d < THRESHOLD) buzzed = false;
    },
    end(d: number) {
      dragging = false;
      dx = 0;
      buzzed = false;
      if (d >= THRESHOLD && m.id > 0) reply();
    },
  };

  const tag: Record<string, string> = { button: 'tapped', form: 'form', select: 'selected', voice: 'voice', photo: 'photo', file: 'file', status: 'status', status_reply: 'status', item: 'item', item_reply: 'item', dismiss: 'status' };

  function reply() {
    store.replyTo = m;
    document.getElementById('composer-input')?.focus();
  }
  function pick(o: string) {
    if (m.answer) return;
    if (!m.select?.multi) return answer(m, 'select', [o]);
    picks = picks.includes(o) ? picks.filter((p) => p !== o) : [...picks, o];
  }
  // a worker's progress line: its name as a chip that jumps to the request it works on
  const worker = $derived(workerName(m));

  // hover trash on a progress row (touch: Delete row in the long-press menu)
  const delRow = () => (store.rowDelete = oneRow(m.host, m));
  const trash = 'shrink-0 rounded p-0.5 text-mute/70 opacity-0 transition-opacity group-hover:opacity-100 hover:text-danger focus-visible:opacity-100 pointer-coarse:hidden';

  function jump() {
    document.getElementById(`m${m.reply_to}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
</script>

<div
  id="m{m.id}"
  bind:this={root}
  class="group relative flex {mine ? 'justify-end' : 'justify-start'} {cont ? '-mt-1.5' : ''} {selecting ? '' : 'pointer-coarse:[-webkit-touch-callout:none]'}"
  role="presentation"
  oncontextmenu={onContext}
  use:longpress={selecting ? null : hold}
  use:swipe={swipeOpts}
>
  {#if dx > 0}
    <span
      class="pointer-events-none absolute top-1/2 left-1 flex size-7 -translate-y-1/2 items-center justify-center rounded-full bg-line/70 text-mute"
      style="opacity: {Math.min(1, dx / THRESHOLD)}; transform: translateY(-50%) scale({0.6 + 0.4 * Math.min(1, dx / THRESHOLD)})"
    ><Reply size={14} /></span>
  {/if}
  <div
    class="flex max-w-[88%] min-w-0 flex-col md:max-w-[75%] has-[table]:max-w-full md:has-[table]:max-w-[92%] {mine ? 'items-end' : 'items-start'} {dragging ? '' : 'transition-transform duration-200'}"
    style={dx ? `transform: translateX(${dx}px)` : undefined}
  >
    {#if peer && !open}
      <button
        class="flex max-w-full min-w-0 items-center gap-1.5 rounded-lg px-2 py-0.5 text-left text-[11px] text-mute transition-colors hover:bg-line/30"
        title="Show message"
        aria-expanded="false"
        onclick={() => (open = true)}
      >
        <Bot size={12} class="shrink-0 text-accent/70" />
        <span class="shrink-0 font-medium text-accent/80">{peerWho}</span>
        <span class="min-w-0 truncate">{peerPreview(m)}</span>
        <span class="shrink-0 text-[10px] opacity-80">{m.action ? relTime(m.created_at, store.minute) : clock(m.created_at)}</span>
      </button>
    {:else if m.kind === 'notice' && worker}
      <!-- a worker's progress line: a title row (chip that jumps to the request, time at the
           right end), the text at full width under it; a repeat of the same worker drops the title -->
      <div
        class="max-w-full min-w-0 rounded-md border-l-2 bg-line/25 py-0.5 pr-2 pl-1.5 text-[11.5px] text-mute"
        style="border-left-color: hsl({workerHue(worker)} 35% 55% / 0.6)"
        title={cont ? worker : undefined}
        data-notice
        data-progress={cont ? 'cont' : 'head'}
      >
        {#if cont}
          {#if m.id > 0}<button class="{trash} float-right ml-1" title="Delete row" aria-label="Delete row" data-row-trash onclick={delRow}><Trash2 size={11} /></button>{/if}
          <span class="float-right ml-2 text-[10px] opacity-80">{clock(m.created_at)}</span>
        {:else}
          <div class="flex min-w-0 items-start gap-2">
            <button
              class="flex min-w-0 items-start gap-1 rounded-md px-1.5 py-px text-left text-[10.5px] font-medium hover:brightness-125"
              style="color: hsl({workerHue(worker)} 40% 65%); background: hsl({workerHue(worker)} 35% 55% / 0.14)"
              title="{worker}: go to #w{m.reply_to}"
              data-worker={worker}
              onclick={() => m.reply_to && jumpToMessage(m.host, m.reply_to)}
            >
              <Bot size={10} class="mt-0.5 shrink-0" />
              <span class="min-w-0 break-words">{worker}</span>
            </button>
            <span class="mt-px ml-auto shrink-0 text-[10px] opacity-80">{clock(m.created_at)}</span>
            {#if m.id > 0}<button class="{trash} -mr-1" title="Delete row" aria-label="Delete row" data-row-trash onclick={delRow}><Trash2 size={11} /></button>{/if}
          </div>
        {/if}
        <div class="rich min-w-0" use:enhance={refOpts(m.host)}>{@html body}</div>
      </div>
    {:else if m.kind === 'notice'}
      <!-- a hub note: the assistant sorted a message of the user out of the Inbox (the thread
           and the reply are refs, a tap opens them), a busy receipt -->
      <div class="flex max-w-full min-w-0 items-start gap-1.5 rounded-lg bg-line/25 px-2.5 py-1 text-[11.5px] text-mute" data-notice>
        <CornerDownRight size={12} class="mt-0.5 shrink-0 text-accent/70" />
        <div class="rich min-w-0" use:enhance={refOpts(m.host)}>{@html body}</div>
        <span class="mt-px shrink-0 text-[10px] opacity-80">{clock(m.created_at)}</span>
      </div>
    {:else}
    <div
      role="presentation"
      onclick={fold}
      class="relative max-w-full min-w-0 rounded-2xl px-3.5 py-2 text-[13px] shadow-[0_1px_1px_rgba(0,0,0,0.03)]
        {mine ? 'rounded-br-md bg-mine' : peer ? 'rounded-bl-md border border-dashed border-accent/40 bg-accent-soft/40' : card === 'question' ? 'rounded-bl-md border border-line/70 bg-line/25' : 'rounded-bl-md border border-line bg-raised'}
        {card === 'action' ? `border-l-[3px] ${done ? 'border-l-busy/40' : 'border-l-busy'}` : ''} {card === 'question' && done ? 'opacity-70' : ''}
        {m.failed ? 'ring-1 ring-danger/50' : ''} {selecting ? 'select-text ring-2 ring-accent/40' : 'pointer-coarse:select-none'}"
    >
      {#if card === 'action'}
        <span
          class="absolute -top-1.5 -right-1.5 flex size-4 items-center justify-center rounded-full ring-2 ring-panel {done ? 'bg-line text-mute' : 'bg-busy/20 text-busy'}"
          title={done ? 'Action done' : due ? `Action needed, due ${due}` : 'Action needed'}
          aria-label={done ? 'Action done' : 'Action needed'}
        ><Bell size={9} strokeWidth={2.25} /></span>
      {/if}
      {#if peer}
        <button
          class="mb-1 flex items-center gap-1 text-[10.5px] font-medium text-accent"
          title="Collapse"
          aria-expanded="true"
          onclick={() => (open = false)}
        >
          <Bot size={12} />
          <span>{peerWho}</span>
          <span class="font-normal text-mute">· #p{m.peer_ref ?? m.id}</span>
          <ChevronUp size={11} class="text-mute" />
        </button>
      {/if}
      {#if m.reply_to}
        <button class="mb-1.5 block w-full rounded-md border-l-2 border-accent bg-line/30 px-2 py-1 text-left text-[11.5px] text-mute" onclick={jump}>
          <span class="line-clamp-2">{quotedItem ? quotedItem.text : quoted ? plain(quoted.html) || quoted.text || (quoted.images?.length ? '(photo)' : quoted.files?.length ? quoted.files.map((f) => f.name).join(', ') : '(voice)') : `#w${m.reply_to}`}</span>
        </button>
      {/if}
      {#if mine && tag[m.kind]}
        <div class="mb-0.5 text-[10px] font-medium tracking-wide text-accent uppercase">{tag[m.kind]}</div>
      {/if}
      {#if m.images?.length}
        <div class="mb-1 grid gap-1 {m.images.length > 1 ? 'grid-cols-2' : ''}">
          {#each m.images as src (src)}
            <button class="block overflow-hidden rounded-lg" onclick={() => (viewing = { url: src, name: '', kind: 'image' })} aria-label="View photo">
              <img {src} alt="" loading="lazy" class="max-h-64 w-full object-cover {m.images.length > 1 ? 'aspect-square' : ''}" />
            </button>
          {/each}
        </div>
      {/if}
      {#if shots.length}
        <div class="mb-1 grid gap-1 {shots.length > 1 ? 'grid-cols-2' : ''}" data-file-images>
          {#each shots as f (f.url)}
            <button class="block overflow-hidden rounded-lg" onclick={() => (viewing = { url: f.url, name: f.name, kind: 'image' })} aria-label="View {f.name}" title={f.name}>
              <img
                src={f.url}
                alt={f.name}
                loading="lazy"
                onerror={() => (broken = [...broken, f.url])}
                class="max-h-64 w-full object-cover {/\.svg$/i.test(f.url) ? 'bg-white' : ''} {shots.length > 1 ? 'aspect-square' : ''}"
              />
            </button>
          {/each}
        </div>
      {/if}
      {#if docs.length}
        <div class="mb-1 flex flex-col gap-1" data-files>
          {#each docs as f (f.url)}
            {@const pdf = kindOf(f.url) === 'pdf'}
            <a
              href={f.url}
              download={pdf ? undefined : f.name}
              class="flex max-w-72 min-w-0 items-center gap-2 rounded-lg border border-line/80 bg-panel/60 px-2.5 py-1.5 text-[12px] text-ink no-underline transition-colors hover:border-accent/50"
              title="{pdf ? 'Open' : 'Download'} {f.name}"
              onclick={(e) => {
                if (!pdf) return;
                e.preventDefault();
                viewing = { url: f.url, name: f.name, kind: 'pdf' };
              }}
            >
              <FileText size={16} strokeWidth={1.75} class="shrink-0 text-accent/80" />
              <span class="min-w-0 flex-1 truncate">{f.name}</span>
              <span class="shrink-0 text-[10.5px] text-mute">{fileSize(f.size)}</span>
              {#if pdf}<Eye size={13} class="shrink-0 text-mute" />{:else}<Download size={13} class="shrink-0 text-mute" />{/if}
            </a>
          {/each}
        </div>
      {/if}
      {#if m.kind === 'voice' && m.audio_url}
        <audio controls preload="none" src={m.audio_url} class="h-9 w-60 max-w-full"></audio>
        <div class="mt-1 text-[12.5px] {m.text ? '' : 'text-mute italic'}" data-msg-text>{m.text || 'Transcribing…'}</div>
      {:else}
        <div class="rich" data-msg-text use:enhance={refOpts(m.host)} use:openuiBlocks={{ on: openui.on, tap: m.direction === 'out' && !peer ? tap : undefined }}>{@html body}</div>
      {/if}
      {#if !mine && m.audio_url}
        <audio controls preload="none" src={m.audio_url} class="mt-2 h-9 w-60 max-w-full"></audio>
      {/if}

      <MsgButtons {m} />

      {#if m.select && !m.answer}
        {@const sel = (chosen as string[] | undefined) ?? picks}
        <div class="mt-2 flex flex-wrap gap-1">
          {#each m.select.options as o (o)}
            <button
              class="rounded-full border px-2.5 py-1 text-[12px] transition-colors
                {sel.includes(o) ? 'border-accent bg-accent-soft text-ink' : 'border-line text-mute hover:text-ink'}
                {m.answer && !sel.includes(o) ? 'opacity-45' : ''}"
              disabled={!!m.answer}
              onclick={() => pick(o)}
            >{m.select.multi ? (sel.includes(o) ? '☑ ' : '☐ ') : ''}{o}</button>
          {/each}
        </div>
        {#if m.select.multi && !m.answer}
          <button
            class="mt-1.5 rounded-lg bg-accent px-3 py-1 text-[12px] font-medium text-panel disabled:opacity-40"
            disabled={!picks.length}
            onclick={() => answer(m, 'select', picks)}
          >Send {picks.length || ''}</button>
        {/if}
      {/if}

      {#if m.form}<div class="select-text"><FormView {m} /></div>{/if}
      {#if m.items?.length}<MsgItems {m} />{/if}
    </div>

    <div class="mt-0.5 flex items-center gap-1.5 px-1 text-[10.5px] text-mute">
      {#if shownReactions(m).length}<span class="text-[13px]">{shownReactions(m).join(' ')}</span>{/if}
      {#if m.pending && !m.failed}<LoaderCircle size={10} class="animate-spin" />{/if}
      {#if m.failed}<TriangleAlert size={11} class="text-danger" /> failed{/if}
      {#if m.action}<time datetime={m.created_at} title={new Date(m.created_at).toLocaleString()}>{relTime(m.created_at, store.minute)}</time>{:else}<span>{clock(m.created_at)}</span>{/if}
      {#if m.thread_id && viewOf(m.host) === 'all'}
        <button class="flex max-w-[10rem] items-center gap-0.5 rounded px-1 opacity-80 hover:text-ink hover:opacity-100" title="Open thread" onclick={() => setView(m.host, m.thread_id!)} data-thread-chip>
          <Hash size={10} class="shrink-0" /><span class="truncate">{threadTitle(m.host, m.thread_id) ?? 'thread'}</span>
        </button>
      {/if}
      {#if rc}
        <span class="flex items-center text-[11px] leading-none {rc === 'delivered' || rc === 'queued' ? 'text-mute' : ''}" title={RECEIPTS[rc].label} aria-label={RECEIPTS[rc].label} data-receipt={rc}>
          {#if rc === 'delivered'}<Check size={12} strokeWidth={2.25} />{:else if rc === 'queued'}<Clock size={11} strokeWidth={2.25} />{:else}{RECEIPTS[rc].icon}{/if}
        </span>
      {/if}
      {#if m.id > 0}
        <button class="rounded p-0.5 opacity-70 hover:text-ink hover:opacity-100" title="Reply" aria-label="Reply" onclick={reply}><Reply size={12} /></button>
        <span class="flex items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 pointer-coarse:opacity-60 {readingThis ? '!opacity-100' : ''}">
          <button class="rounded p-0.5 hover:text-ink" title="Copy" onclick={() => copy(plain(m.html) || m.text)}><Copy size={12} /></button>
          <button
            class="rounded p-0.5 hover:text-ink {readingThis ? 'text-accent' : ''}"
            title={reading.phase === 'loading' && readingThis ? 'Preparing audio… (tap to cancel)' : readingThis ? 'Stop reading' : 'Read aloud'}
            aria-label={readingThis ? 'Stop reading' : 'Read aloud'}
            aria-busy={readingThis && reading.phase === 'loading'}
            onclick={() => toggleRead(m)}
          >
            {#if readingThis && reading.phase === 'loading'}<LoaderCircle size={12} class="animate-spin" />
            {:else if readingThis}<Square size={11} fill="currentColor" strokeWidth={0} class="animate-pulse" />
            {:else}<Volume2 size={12} />{/if}
          </button>
          {#if hasMenu()}<button class="rounded p-0.5 hover:text-ink" title="More" aria-label="Message actions" aria-haspopup="menu" onclick={more}><Ellipsis size={12} /></button>{/if}
        </span>
      {/if}
    </div>
    {/if}
  </div>
</div>

{#if viewing}
  <Viewer {...viewing} onclose={() => (viewing = null)} />
{/if}
