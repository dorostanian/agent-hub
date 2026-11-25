<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import AgentPanel from './components/AgentPanel.svelte';
  import ChecklistPanel from './components/ChecklistPanel.svelte';
  import Approvals from './components/Approvals.svelte';
  import Composer from './components/Composer.svelte';
  import DeleteRows from './components/DeleteRows.svelte';
  import Help from './components/Help.svelte';
  import Lock from './components/Lock.svelte';
  import Logo from './components/Logo.svelte';
  import MessageMenu from './components/MessageMenu.svelte';
  import HostHeader from './components/HostHeader.svelte';
  import Messages from './components/Messages.svelte';
  import MobileDrawer from './components/MobileDrawer.svelte';
  import NeedsYou from './components/NeedsYou.svelte';
  import MessageSearch from './components/MessageSearch.svelte';
  import Palette from './components/Palette.svelte';
  import PinnedBar from './components/PinnedBar.svelte';
  import Settings from './components/Settings.svelte';
  import Sidebar from './components/Sidebar.svelte';
  import StatusLine from './components/StatusLine.svelte';
  import ThreadNeeds from './components/ThreadNeeds.svelte';
  import ThreadSummary from './components/ThreadSummary.svelte';
  import ThreadTabs from './components/ThreadTabs.svelte';
  import { auth, checkAuth, watch401 } from './lib/auth.svelte';
  import { PanelLeftOpen } from '@lucide/svelte';
  import { goHistory, inboxView, init, interrupt, select, setView, sidebarHosts, start, stop, store, toggleSidebar } from './lib/store.svelte';
  import { bootDone, hideBoot } from './lib/boot';
  import { historyKey } from './lib/history';
  import { isSidebarShortcut } from './lib/sidebar';
  import { isInboxShortcut } from './lib/threads';

  onMount(() => {
    watch401();
    init();
    checkAuth();
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
    // a hub that never answers: the app's own "Connecting to the hub…" takes over
    setTimeout(hideBoot, 8000);
  });

  $effect(() => {
    if (bootDone(auth.state, store.ready)) hideBoot();
  });

  // PIN lock: data only while this device is unlocked; locking drops it again
  $effect(() => {
    const state = auth.state;
    untrack(() => (state === 'open' ? start() : state !== 'checking' && stop()));
  });

  $effect(() => {
    const total = store.hosts.reduce((n, h) => n + (h.unread || 0), 0);
    const nav = navigator as Navigator & { setAppBadge?: (n: number) => Promise<void>; clearAppBadge?: () => Promise<void> };
    (total ? nav.setAppBadge?.(total) : nav.clearAppBadge?.())?.catch(() => {});
    document.title = total ? `(${total}) Agent Hub` : 'Agent Hub';
  });

  function onKey(e: KeyboardEvent) {
    if (auth.state !== 'open') return;
    const mod = e.metaKey || e.ctrlKey;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName);
    const dir = historyKey(e);
    if (dir) {
      // never a text editing key, so also while typing
      e.preventDefault();
      goHistory(dir);
    } else if (mod && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      store.palette = store.palette ? null : 'all';
    } else if (isSidebarShortcut(e)) {
      e.preventDefault();
      toggleSidebar();
    } else if (mod && e.shiftKey && e.key.toLowerCase() === 'i') {
      e.preventDefault();
      interrupt();
    } else if (isInboxShortcut(e, typing || (e.target as HTMLElement).isContentEditable)) {
      if (store.current) {
        e.preventDefault();
        setView(store.current, inboxView(store.current));
      }
    } else if (mod && /^[1-9]$/.test(e.key)) {
      const h = sidebarHosts()[Number(e.key) - 1];
      if (h) {
        e.preventDefault();
        select(h.name);
      }
    } else if (e.key === 'Escape') {
      if (store.palette || store.search || store.help || store.settings || store.agent || store.sidebar || store.needs || store.checklistSheet || store.agentList) {
        store.palette = null;
        store.search = false;
        store.help = false;
        store.settings = false;
        store.agent = null;
        store.sidebar = false;
        store.needs = null;
        store.checklistSheet = false;
        store.agentList = false;
      }
    } else if (e.key === '?' && !typing) {
      e.preventDefault();
      store.help = !store.help;
    }
  }
</script>

<svelte:window onkeydown={onKey} />

{#if auth.state !== 'open'}
  <Lock />
{:else}
  <div class="flex h-dvh overflow-hidden">
    <div class="hidden w-64 shrink-0 border-r border-line {store.sidebarHidden ? '' : 'md:block'}" data-sidebar={store.sidebarHidden ? 'hidden' : 'shown'}>
      <Sidebar />
    </div>
    <MobileDrawer />

    <main class="flex min-w-0 flex-1 flex-col">
      {#if store.current}
        <HostHeader />
        <ThreadTabs />
        <PinnedBar />
        <Messages />
        <ThreadNeeds />
        <StatusLine />
        <ThreadSummary />
        <Composer />
      {:else}
        <div class="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
          <Logo class="size-12 opacity-80" />
          <p class="max-w-xs text-[12.5px] leading-relaxed text-mute">
            {store.connected ? 'Waiting for an assistant to connect. Run a node on a laptop to get started.' : 'Connecting to the hub…'}
          </p>
          <button class="rounded-lg border border-line px-3 py-1.5 text-[12px] md:hidden" onclick={() => (store.sidebar = true)}>Assistants</button>
          {#if store.sidebarHidden}
            <button class="hidden items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:text-ink md:flex" onclick={toggleSidebar}>
              <PanelLeftOpen size={14} strokeWidth={1.75} />Show sidebar
            </button>
          {/if}
        </div>
      {/if}
    </main>
    {#if store.current}<ChecklistPanel />{/if}
  </div>

  <AgentPanel />
  <NeedsYou />
  <Settings />
  <Palette />
  <MessageSearch />
  <Help />
  <MessageMenu />
  <DeleteRows />
  <Approvals />

  {#if store.toast}
    <div class="toast-top pointer-events-none fixed inset-x-0 z-[60] flex justify-center px-4">
      <div class="rounded-full bg-ink px-3.5 py-1.5 text-[12px] text-panel shadow-lg">{store.toast}</div>
    </div>
  {/if}
{/if}
