<script lang="ts">
  import { Bot, Brain, CalendarClock, MessageSquare, Network, Plug, ScrollText, Server, UserRound, X } from '@lucide/svelte';
  import { untrack } from 'svelte';
  import { HOST_TABS, tabState, type HostTab } from '../lib/hostinfo';
  import { loadHost, loadPeers, panel } from '../lib/settings.svelte';
  import { store } from '../lib/store.svelte';
  import AppsSettings from './AppsSettings.svelte';
  import EffortSettings from './EffortSettings.svelte';
  import MessageMenuSettings from './MessageMenuSettings.svelte';
  import DevicesSettings from './DevicesSettings.svelte';
  import PinSettings from './PinSettings.svelte';
  import SecretsSettings from './SecretsSettings.svelte';
  import VoiceSettings from './VoiceSettings.svelte';
  import AccountTab from './settings/AccountTab.svelte';
  import ChatSettings from './settings/ChatSettings.svelte';
  import ConnectorsTab from './settings/ConnectorsTab.svelte';
  import HostTab_ from './settings/HostTab.svelte';
  import KnowledgeTab from './settings/KnowledgeTab.svelte';
  import Notice from './settings/Notice.svelte';
  import PeersSettings from './settings/PeersSettings.svelte';
  import RulesTab from './settings/RulesTab.svelte';
  import SchedulesTab from './settings/SchedulesTab.svelte';

  // Two scopes: Agent-hub = one value for the whole app and every assistant (/api/settings/...);
  // Assistants = per host, picked here (/api/hosts/{name}/settings/...).
  let wasOpen = false;
  $effect(() => {
    const open = store.settings;
    if (open && !wasOpen) {
      untrack(() => {
        panel.host = store.current ?? store.hosts[0]?.name ?? null;
        loadPeers();
      });
    }
    wasOpen = open;
  });

  const host = $derived(store.hosts.find((h) => h.name === panel.host) ?? null);
  const s = $derived(panel.host ? panel.hosts[panel.host] : undefined);
  // fresh capabilities come with every host event; the snapshot only on load and refresh
  const caps = $derived(host?.capabilities ?? null);
  const state = $derived(tabState(caps, panel.tab));

  $effect(() => {
    const name = store.settings && panel.scope === 'assistant' ? panel.host : null;
    if (name) untrack(() => loadHost(name));
  });

  const TABS: Record<HostTab, { label: string; icon: typeof Bot }> = {
    chat: { label: 'Chat', icon: MessageSquare },
    host: { label: 'Host', icon: Server },
    account: { label: 'Account', icon: UserRound },
    connectors: { label: 'Connect', icon: Plug },
    schedules: { label: 'Jobs', icon: CalendarClock },
    rules: { label: 'Rules', icon: ScrollText },
    knowledge: { label: 'Knowledge', icon: Brain },
  };
  const WHAT: Record<HostTab, string> = {
    chat: '',
    host: 'host details',
    account: 'an account (opencode or no agent CLI found)',
    connectors: 'MCP connectors (opencode or no agent CLI found)',
    schedules: 'launchd jobs',
    rules: 'assistant rules',
    knowledge: 'a memory directory (set MEMORY_DIR on the node if it lives elsewhere)',
  };
</script>

{#if store.settings}
  <div class="fixed inset-0 z-30 bg-black/20" role="presentation" onclick={() => (store.settings = false)}></div>
  <section class="safe-top fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-line bg-panel shadow-xl md:w-[480px]">
    <div class="flex items-center gap-2 px-4 pt-3 pb-2">
      <h2 class="text-[13px] font-semibold">Settings</h2>
      <button class="ml-auto rounded-md p-1 text-mute hover:bg-line/50" onclick={() => (store.settings = false)} aria-label="Close"><X size={16} /></button>
    </div>

    <div class="px-4 pb-2">
      <div class="grid grid-cols-2 gap-1 rounded-lg bg-line/40 p-0.5" role="tablist" aria-label="Settings scope">
        {#each [{ key: 'hub', label: 'Agent-hub', hint: 'all assistants', icon: Network }, { key: 'assistant', label: 'Assistants', hint: 'per host', icon: Bot }] as const as sc (sc.key)}
          <button
            role="tab"
            aria-selected={panel.scope === sc.key}
            class="flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-[12px] transition-colors
              {panel.scope === sc.key ? 'bg-raised font-medium text-ink shadow-sm' : 'text-mute hover:text-ink'}"
            onclick={() => (panel.scope = sc.key)}
          >
            <sc.icon size={13} class={panel.scope === sc.key ? 'text-accent' : ''} />
            {sc.label}
            <span class="text-[10.5px] font-normal text-mute">· {sc.hint}</span>
          </button>
        {/each}
      </div>
    </div>

    {#if panel.scope === 'hub'}
      <div class="scroll-thin flex-1 space-y-6 overflow-y-auto border-t border-line px-4 py-4">
        <div class="text-[11px] text-mute">One value for the whole app and every assistant.</div>
        <EffortSettings />
        <PeersSettings />
        <!-- Message menu (hub-wide): MessageMenuSettings.svelte -->
        <MessageMenuSettings />
        <VoiceSettings />
        <AppsSettings />
        <SecretsSettings />
        <PinSettings />
        <DevicesSettings />
      </div>
      <div class="safe-bottom flex border-t border-line px-4 pt-2">
        <button class="ml-auto rounded-lg px-3 py-1.5 text-[12px] text-mute hover:bg-line/50" onclick={() => (store.settings = false)}>Close</button>
      </div>
    {:else}
      <div class="border-t border-line px-4 pt-2.5">
        <div class="flex flex-wrap gap-1" role="radiogroup" aria-label="Assistant">
          {#each store.hosts as h (h.name)}
            <button
              role="radio"
              aria-checked={panel.host === h.name}
              class="flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11.5px] transition-colors
                {panel.host === h.name ? 'border-accent/50 bg-accent-soft font-medium text-accent' : 'border-line text-mute hover:text-ink'}"
              onclick={() => (panel.host = h.name)}
            >
              <span class="size-1.5 rounded-full {h.online ? 'bg-idle' : 'bg-mute/40'}"></span>{h.name}
            </button>
          {/each}
        </div>
        <div class="-mx-1.5 mt-2.5 grid grid-cols-7" role="tablist" aria-label="Assistant settings">
          {#each HOST_TABS as t (t)}
            {@const st = tabState(caps, t)}
            {@const T = TABS[t]}
            <button
              role="tab"
              aria-selected={panel.tab === t}
              class="flex flex-col items-center gap-0.5 border-b-2 px-0 pb-1.5 pt-1 text-[10px] tracking-tight transition-colors
                {panel.tab === t ? 'border-accent text-accent' : 'border-transparent text-mute hover:text-ink'}
                {st === 'ok' ? '' : 'opacity-45'}"
              title={st === 'off' ? `Not reported by this host` : st === 'update' ? 'Update the node to see this' : T.label}
              onclick={() => (panel.tab = t)}
            >
              <T.icon size={14} />
              <span class="max-w-full truncate">{T.label}</span>
            </button>
          {/each}
        </div>
      </div>
      {#if !host}
        <div class="flex-1 border-t border-line p-4 text-[12px] text-mute">No assistant connected.</div>
      {:else if panel.tab === 'chat'}
        <div class="flex min-h-0 flex-1 flex-col border-t border-line">
          {#key host.name}<ChatSettings {host} />{/key}
        </div>
      {:else}
        <div class="scroll-thin flex-1 overflow-y-auto border-t border-line px-4 py-4">
          {#if state === 'update'}
            <Notice tone="busy">{host.name} runs an older node that does not report {caps ? WHAT[panel.tab].split(' (')[0] : 'settings'}. Update it on that laptop: <code class="font-mono">task node:update</code>.</Notice>
          {:else if state === 'off'}
            <Notice>{host.name} does not report {WHAT[panel.tab]}.</Notice>
          {:else if !s}
            <div class="text-[11px] text-mute">Loading…</div>
          {:else if panel.tab === 'host'}
            <HostTab_ {s} />
          {:else if panel.tab === 'account'}
            <AccountTab {s} />
          {:else if panel.tab === 'connectors'}
            <ConnectorsTab {s} />
          {:else if panel.tab === 'schedules'}
            <SchedulesTab {s} />
          {:else if panel.tab === 'rules'}
            <RulesTab {s} />
          {:else if panel.tab === 'knowledge'}
            <KnowledgeTab {s} />
          {/if}
        </div>
        <div class="safe-bottom flex border-t border-line px-4 pt-2">
          <span class="self-center text-[10.5px] text-mute">{panel.tab === 'knowledge' ? 'Changes apply after your yes in chat.' : 'Edits come in a later version.'}</span>
          <button class="ml-auto rounded-lg px-3 py-1.5 text-[12px] text-mute hover:bg-line/50" onclick={() => (store.settings = false)}>Close</button>
        </div>
      {/if}
    {/if}
  </section>
{/if}
