<script lang="ts">
  import { Ban, Check, Star } from '@lucide/svelte';
  import { peerCell, togglePair, toggleTrusted, type PeerPatch } from '../../lib/hostinfo';
  import { panel, patchPeers } from '../../lib/settings.svelte';
  import Notice from './Notice.svelte';

  let busy = $state(false);
  const p = $derived(panel.peers);
  async function apply(patch: PeerPatch) {
    busy = true;
    await patchPeers(patch);
    busy = false;
  }
  const short = (n: string) => (n.length > 8 ? `${n.slice(0, 7)}…` : n);
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">Assistant to assistant</div>
    <div class="text-[11px] text-mute">Who may message whom with hub-send. The hub enforces it; a blocked assistant is told to stop and ask you.</div>
  </div>
  {#if !p}
    <div class="text-[11px] text-mute">Loading…</div>
  {:else}
    {#if !p.saved}
      <div class="mb-2">
        <Notice tone="busy">
          No policy yet: every assistant can message every other.
          <button class="mt-1.5 block rounded-md bg-accent px-2.5 py-1 text-[11.5px] font-medium text-panel disabled:opacity-50" disabled={busy} onclick={() => apply({})}>Turn on with defaults</button>
          <span class="mt-1 block text-[10.5px] text-mute">personal trusted (talks to everyone), mondrio and bmw never directly, new hosts only with personal.</span>
        </Notice>
      </div>
    {/if}
    <div class="rounded-lg border border-line bg-raised p-1.5 {p.saved ? '' : 'opacity-60'}">
      <table class="w-full table-fixed border-separate border-spacing-1 text-[11px]">
        <thead>
          <tr>
            <th class="w-[32%] text-left text-[10px] font-normal text-mute">from ↓ to →</th>
            {#each p.hosts as to (to)}<th class="truncate text-[10.5px] font-medium" title={to}>{short(to)}</th>{/each}
          </tr>
        </thead>
        <tbody>
          {#each p.hosts as from (from)}
            {@const trusted = p.trusted.includes(from)}
            <tr>
              <th class="text-left font-medium">
                <button
                  class="flex w-full min-w-0 items-center gap-1 rounded px-0.5 text-left disabled:cursor-default"
                  disabled={!p.saved || busy}
                  title={trusted ? `${from} is trusted: tap to untrust` : `Trust ${from}`}
                  aria-pressed={trusted}
                  onclick={() => apply(toggleTrusted(p, from))}
                >
                  <Star size={11} class="shrink-0 {trusted ? 'fill-current text-busy' : 'text-mute/40'}" />
                  <span class="truncate text-[11px]">{from}</span>
                </button>
              </th>
              {#each p.hosts as to (to)}
                <td>
                  {#if from === to}
                    <div class="h-7 rounded-md bg-line/30"></div>
                  {:else}
                    {@const c = peerCell(p, from, to)}
                    <button
                      class="relative flex h-7 w-full items-center justify-center rounded-md transition-colors disabled:cursor-default
                        {c.allowed ? 'bg-idle/15 text-idle' : 'bg-danger/10 text-danger'}"
                      disabled={!p.saved || busy}
                      title="{from} to {to}: {c.allowed ? 'allowed' : 'blocked'}{c.explicit ? ' (set by hand)' : ''}"
                      aria-label="{from} to {to}: {c.allowed ? 'allowed' : 'blocked'}"
                      onclick={() => apply(togglePair(p, from, to))}
                    >
                      {#if c.allowed}<Check size={13} />{:else}<Ban size={12} />{/if}
                      {#if c.explicit}<span class="absolute right-1 top-1 size-1 rounded-full bg-current"></span>{/if}
                    </button>
                  {/if}
                </td>
              {/each}
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    <div class="mt-1.5 text-[10.5px] leading-snug text-mute">
      Rows send to columns. <Star size={10} class="inline fill-current text-busy" /> trusted: talks to everyone unless a cell says otherwise. A dot marks a cell set by hand. Tap a cell to flip that direction.
    </div>
  {/if}
</div>
