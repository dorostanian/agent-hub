<script lang="ts">
  import { CircleCheck, CircleDashed, CircleX, KeyRound } from '@lucide/svelte';
  import { ago, connectorRows, type HostSettings } from '../../lib/hostinfo';
  import { store } from '../../lib/store.svelte';
  import InfoHead from './InfoHead.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const c = $derived(s.info.connectors);
  const live = $derived(s.info.mcp_live);
  const rows = $derived(connectorRows(c, live));
  const ICON = { connected: CircleCheck, failed: CircleX, needs_auth: KeyRound, unknown: CircleDashed };
  const TONE = { connected: 'text-idle', failed: 'text-danger', needs_auth: 'text-busy', unknown: 'text-mute' };
</script>

<InfoHead
  name={s.host}
  title="Connectors"
  parts={['connectors', 'mcp_live']}
  at={c?.at}
  hint={live?.at ? `live status ${ago(live.at, store.now)}` : 'Refresh also checks live status (up to 60 s)'}
/>
{#if live?.error}<div class="mb-2"><Notice tone="busy">{live.error}</Notice></div>{/if}
{#if !rows.length}
  <Notice>{c ? 'No MCP servers configured.' : 'No connector data yet. Tap Refresh.'}</Notice>
{:else}
  <div class="divide-y divide-line rounded-lg border border-line bg-raised">
    {#each rows as r (r.scope + r.name)}
      {@const Icon = ICON[r.status ?? 'unknown']}
      <div class="flex items-center gap-2 px-2.5 py-1.5 {r.off ? 'opacity-55' : ''}">
        <Icon size={14} class="shrink-0 {r.status ? TONE[r.status] : 'text-mute/50'}" />
        <div class="min-w-0 flex-1">
          <div class="truncate text-[12px]">{r.name}</div>
          {#if r.label && r.status !== 'connected'}<div class="truncate text-[10.5px] {TONE[r.status ?? 'unknown']}">{r.label}</div>{/if}
        </div>
        {#if r.off}<span class="rounded bg-line/60 px-1.5 py-px text-[10px] text-mute">off</span>{/if}
        {#if r.type}<span class="font-mono text-[10px] text-mute">{r.type}</span>{/if}
        <span class="rounded bg-accent-soft px-1.5 py-px text-[10px] text-accent">{r.scope}</span>
      </div>
    {/each}
  </div>
  {#if c?.cwd}<div class="mt-1.5 truncate text-[10.5px] text-mute">Project: <span class="font-mono">{c.cwd}</span></div>{/if}
{/if}
