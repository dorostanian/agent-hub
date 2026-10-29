<script lang="ts">
  import { onMount } from 'svelte';
  import AgentPanel from './components/AgentPanel.svelte';
  import Composer from './components/Composer.svelte';
  import Help from './components/Help.svelte';
  import Logo from './components/Logo.svelte';
  import HostHeader from './components/HostHeader.svelte';
  import Messages from './components/Messages.svelte';
  import Palette from './components/Palette.svelte';
  import Settings from './components/Settings.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import StatusLine from './components/StatusLine.svelte';
  import { init, interrupt, select, store } from './lib/store.svelte';

  onMount(() => {
    init();
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  });

  $effect(() => {
    const total = store.hosts.reduce((n, h) => n + (h.unread || 0), 0);
    const nav = navigator as Navigator & { setAppBadge?: (n: number) => Promise<void>; clearAppBadge?: () => Promise<void> };
    (total ? nav.setAppBadge?.(total) : nav.clearAppBadge?.())?.catch(() => {});
    document.title = total ? `(${total}) Agent Hub` : 'Agent Hub';
  });

  function onKey(e: KeyboardEvent) {
    const mod = e.metaKey || e.ctrlKey;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName);
    if (mod && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      store.palette = store.palette ? null : 'all';
    } else if (mod && e.shiftKey && e.key.toLowerCase() === 'i') {
      e.preventDefault();
      interrupt();
    } else if (mod && /^[1-9]$/.test(e.key)) {
      const h = store.hosts[Number(e.key) - 1];
      if (h) {
        e.preventDefault();
        select(h.name);
      }
    } else if (e.key === 'Escape') {
      if (store.palette || store.help || store.settings || store.agent || store.sidebar) {
        store.palette = null;
        store.help = false;
        store.settings = false;
        store.agent = null;
        store.sidebar = false;
      }
    } else if (e.key === '?' && !typing) {
      e.preventDefault();
      store.help = !store.help;
    }
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="flex h-dvh overflow-hidden">
  <div class="hidden w-64 shrink-0 border-r border-line md:block">
    <Sidebar />
  </div>
  {#if store.sidebar}
    <div class="fixed inset-0 z-40 bg-black/25 md:hidden" role="presentation" onclick={() => (store.sidebar = false)}></div>
    <div class="fixed inset-y-0 left-0 z-50 w-[78%] max-w-xs shadow-2xl md:hidden">
      <Sidebar />
    </div>
  {/if}

  <main class="flex min-w-0 flex-1 flex-col">
    {#if store.current}
      <HostHeader />
      <Messages />
      <StatusLine />
      <Composer />
    {:else}
      <div class="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
        <Logo class="size-12 opacity-80" />
        <p class="max-w-xs text-[12.5px] leading-relaxed text-mute">
          {store.connected ? 'Waiting for an assistant to connect. Run a node on a laptop to get started.' : 'Connecting to the hub…'}
        </p>
        <button class="rounded-lg border border-line px-3 py-1.5 text-[12px] md:hidden" onclick={() => (store.sidebar = true)}>Assistants</button>
      </div>
    {/if}
  </main>
</div>

<AgentPanel />
<Settings />
<Palette />
<Help />

{#if store.toast}
  <div class="pointer-events-none fixed inset-x-0 bottom-24 z-[60] flex justify-center px-4">
    <div class="rounded-full bg-ink px-3.5 py-1.5 text-[12px] text-panel shadow-lg">{store.toast}</div>
  </div>
{/if}
