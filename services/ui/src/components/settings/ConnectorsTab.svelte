<script lang="ts">
  import { AppWindow, ChevronDown, CodeXml, House, KeyRound, ListTodo, Mail, MessagesSquare, Plane, Plug, Puzzle, RotateCcw, Wallet } from '@lucide/svelte';
  import { ago, checkedWithoutSwitches, connectorCounts, connectorGroups, KIND_LABEL, toggleHint, type Connector, type HostSettings } from '../../lib/hostinfo';
  import { panel, toggleConnector } from '../../lib/settings.svelte';
  import { restartSession, store } from '../../lib/store.svelte';
  import InfoHead from './InfoHead.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const c = $derived(s.info.connectors);
  const g = $derived(connectorGroups(c?.items));
  const n = $derived(connectorCounts(c?.items));
  let showOff = $state(false);
  const sent = $derived(panel.toggling[s.host] ?? {});
  const online = $derived(store.hosts.find((h) => h.name === s.host)?.online ?? false);

  const ICON: Record<string, typeof Plug> = {
    'Mail & calendar': Mail,
    Messaging: MessagesSquare,
    'Tasks & docs': ListTodo,
    Finance: Wallet,
    Secrets: KeyRound,
    'Home & car': House,
    Travel: Plane,
    'Browser & desktop': AppWindow,
    'Dev & data': CodeXml,
    Other: Puzzle,
  };
  const DOT = { ok: 'bg-idle', failing: 'bg-danger', unknown: 'bg-busy', off: 'bg-mute/40' };
  const TEXT = { ok: 'text-mute', failing: 'text-danger', unknown: 'text-busy', off: 'text-mute' };
  const preferred = (r: Connector) => r.kind === 'api-token' || r.kind === 'service-account';
</script>

{#snippet row(r: Connector)}
  {@const on = sent[r.name]?.enabled ?? !r.disabled}
  <div class="flex items-center gap-2 px-2.5 py-1.5 {on ? '' : 'opacity-55'}" title={`${r.health}, checked ${ago(r.checked_at, store.now)}`}>
    <span class="size-2 shrink-0 rounded-full {DOT[r.health] ?? DOT.unknown}" aria-label={r.health}></span>
    <div class="min-w-0 flex-1">
      <div class="truncate text-[12px]">{r.name}</div>
      {#if r.error || r.detail}
        <div class="truncate text-[10.5px] {r.error ? (TEXT[r.health] ?? TEXT.unknown) : 'text-mute'}">
          {r.health === 'unknown' ? 'not checked: ' : ''}{r.error ?? r.detail}
        </div>
      {/if}
    </div>
    <span class="shrink-0 rounded px-1.5 py-px text-[10px] {preferred(r) ? 'bg-accent-soft text-accent' : 'bg-line/60 text-mute'}">{KIND_LABEL[r.kind] ?? r.kind}</span>
    <span class="flex shrink-0" title={toggleHint(r)}>
      <input
        type="checkbox"
        role="switch"
        class="size-3.5 accent-[var(--accent)] disabled:cursor-not-allowed disabled:opacity-40"
        aria-label={`${r.name} on for this assistant`}
        checked={on}
        disabled={!r.toggle || !online || r.name in sent}
        onchange={(e) => toggleConnector(s.host, r.name, e.currentTarget.checked)}
      />
    </span>
  </div>
{/snippet}

<InfoHead
  name={s.host}
  title="Connectors"
  parts={['connectors']}
  at={c?.at}
  hint={c?.checked_at ? `checked ${ago(c.checked_at, store.now)}, again every 30 min` : 'Refresh checks every connector (up to 60 s)'}
/>
{#if c && !c.items}
  <Notice tone="busy">{s.host} runs an older node that lists MCP servers without health. Update it on that laptop: <code class="font-mono">task node:update</code>.</Notice>
{:else if !c}
  <Notice>No connector data yet. Tap Refresh.</Notice>
{:else}
  <div class="mb-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-mute">
    <span class="flex items-center gap-1"><span class="size-2 rounded-full bg-idle"></span>{n.ok} healthy</span>
    {#if n.failing}<span class="flex items-center gap-1 text-danger"><span class="size-2 rounded-full bg-danger"></span>{n.failing} failing</span>{/if}
    {#if n.unknown}<span class="flex items-center gap-1 text-busy"><span class="size-2 rounded-full bg-busy"></span>{n.unknown} not checked</span>{/if}
    <span class="ml-auto text-[10.5px]">token first, cloud MCP last</span>
  </div>
  {#if c.config_error}<div class="mb-2"><Notice tone="busy">Connectors file: {c.config_error}</Notice></div>{/if}
  {#if checkedWithoutSwitches(c.items)}
    <div class="mb-2"><Notice tone="busy">Checked by a node that could not switch connectors yet. Tap Refresh; if the switches stay grey, update the node on that laptop: <code class="font-mono">task node:update</code>.</Notice></div>
  {/if}
  {#if c.restart?.length}
    <div class="mb-2">
      <Notice tone="busy">
        <div class="flex items-center gap-2">
          <span class="min-w-0 flex-1">Restart session to apply: {c.restart.join(', ')}</span>
          <button
            class="flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium hover:bg-busy/15 disabled:opacity-40"
            disabled={!online}
            onclick={() => restartSession(s.host)}
          ><RotateCcw size={12} /> Restart session</button>
        </div>
      </Notice>
    </div>
  {/if}
  <div class="space-y-3">
    {#each g.groups as grp (grp.category)}
      {@const Icon = ICON[grp.category] ?? Plug}
      <section>
        <div class="mb-1 flex items-center gap-1.5 px-0.5 text-[10.5px] text-mute">
          <Icon size={12} class="shrink-0" />
          <span class="font-medium tracking-wide uppercase">{grp.category}</span>
          <span>{grp.items.length}</span>
          {#if grp.failing}<span class="text-danger">· {grp.failing} failing</span>{/if}
          {#if grp.unknown}<span class="text-busy">· {grp.unknown} not checked</span>{/if}
        </div>
        <div class="divide-y divide-line rounded-lg border border-line bg-raised">
          {#each grp.items as r (r.name)}{@render row(r)}{/each}
        </div>
      </section>
    {/each}
    {#if g.off.length}
      <section>
        <button class="flex w-full items-center gap-1.5 px-0.5 text-[10.5px] text-mute hover:text-ink" onclick={() => (showOff = !showOff)} aria-expanded={showOff}>
          <Plug size={12} class="shrink-0" />
          <span class="font-medium tracking-wide uppercase">Not connected</span>
          <span>{g.off.length}</span>
          <ChevronDown size={12} class="ml-auto transition-transform {showOff ? 'rotate-180' : ''}" />
        </button>
        {#if showOff}
          <div class="mt-1 divide-y divide-line rounded-lg border border-line bg-raised opacity-70">
            {#each g.off as r (r.name)}{@render row(r)}{/each}
          </div>
        {/if}
      </section>
    {/if}
  </div>
  <div class="mt-2 truncate text-[10.5px] text-mute">
    {c.config ? 'Tokens and scripts from' : 'Add tokens and scripts in'} <span class="font-mono">{c.config ?? 'assistant/connectors.local.json'}</span>
  </div>
{/if}
