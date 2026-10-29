<script lang="ts">
  import { tick } from 'svelte';
  import { ArrowLeft, ChevronRight } from '@lucide/svelte';
  import { ICONS, closeMenu, itemsFor, menu } from '../lib/menu.svelte';
  import { LABELS, forwardText, messageText, msgRef, placeMenu, type MenuAction } from '../lib/msgmenu';
  import { select, store, toast } from '../lib/store.svelte';
  import { clock, copy } from '../lib/util';
  import { toggleRead } from '../lib/player.svelte';

  // one menu for every bubble: a popover at the pointer on desktop, a bottom sheet on touch
  const o = $derived(menu.open);
  const others = $derived(o ? store.hosts.filter((h) => h.name !== o.m.host) : []);
  const items = $derived(o ? itemsFor(o.m, others.length) : []);
  let step = $state<'main' | 'forward'>('main');
  let el: HTMLElement | undefined = $state();
  let pos = $state({ left: 0, top: 0 });

  // new menu: back to the main list
  $effect.pre(() => {
    void menu.open;
    step = 'main';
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
      if (step === 'forward') step = 'main';
      else closeMenu();
      return;
    }
    if (!el?.contains(document.activeElement)) return;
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
    else if (e.key === 'ArrowLeft' && step === 'forward') step = 'main';
    else if (e.key === 'Tab') {
      e.preventDefault();
      closeMenu();
    }
  }

  async function run(a: MenuAction) {
    if (!o) return;
    const m = o.m;
    const text = messageText(m);
    if (a === 'forward') {
      step = 'forward';
      return;
    }
    closeMenu();
    if (a === 'reply') {
      store.replyTo = m;
      document.getElementById('composer-input')?.focus();
    } else if (a === 'copy') toast((await copy(text)) ? 'Copied' : 'Copy needs https');
    else if (a === 'copy-id') {
      const id = msgRef(m);
      toast((await copy(id)) ? `Copied ${id}` : 'Copy needs https');
    } else if (a === 'speak') toggleRead(m);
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
      {#if step === 'forward'}
        <button class="-ml-1 rounded p-0.5 hover:bg-line/50 hover:text-ink" onclick={() => (step = 'main')} aria-label="Back"><ArrowLeft size={12} /></button>
        <span class="font-medium tracking-wide uppercase">Forward to</span>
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
          {#if a === 'forward'}<ChevronRight size={size - 2} class="text-mute/70" />{/if}
        </button>
      {/each}
    {:else}
      {#each others as h (h.name)}
        <button role="menuitem" class={row} onclick={() => forward(h.name)}>
          <span class="size-1.5 shrink-0 rounded-full {h.online ? 'bg-idle' : 'bg-mute/40'}"></span>
          <span class="min-w-0 flex-1 truncate">
            {h.name}
            {#if h.description}<span class="ml-1 text-[11px] text-mute">· {h.description}</span>{/if}
          </span>
        </button>
      {/each}
      <p class="px-2.5 pt-1 pb-1.5 text-[10.5px] text-mute/80 {o.sheet ? 'px-3' : ''}">Opens that chat with the message quoted. Nothing is sent until you press send.</p>
    {/if}
  </div>
{/if}
