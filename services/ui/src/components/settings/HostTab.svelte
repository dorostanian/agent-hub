<script lang="ts">
  import { contextPct, fmtTokens, pctTone, type HostSettings } from '../../lib/hostinfo';
  import InfoHead from './InfoHead.svelte';
  import Kv from './Kv.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const h = $derived(s.info.host);
  const caps = $derived(s.capabilities);
  const pct = $derived(contextPct(h));
</script>

<InfoHead name={s.host} title="Host" parts={['host']} at={h?.at} hint="read only for now" />
{#if !h}
  <Notice>No host data yet. Tap Refresh.</Notice>
{:else}
  <div class="rounded-lg border border-line bg-raised px-2.5 py-1">
    <Kv label="Description" value={h.description || '(none)'} />
    <Kv label="Agent" value={[h.agent ?? caps?.agent, caps?.version].filter(Boolean).join(' ')} />
    <Kv label="Model" value={h.model} mono />
    <Kv label="Effort used" value={h.effort} />
    <Kv label="tmux" value={h.tmux_target} mono />
    <Kv label="Working dir" value={h.cwd} mono />
  </div>
  <div class="mt-3 rounded-lg border border-line bg-raised p-2.5">
    <div class="flex items-baseline gap-2 text-[12px]">
      <span class="flex-1">Context</span>
      <span class="tabular-nums text-[11.5px]">{fmtTokens(h.context_tokens)} / {fmtTokens(h.compact_at)}</span>
    </div>
    {#if pct !== null}
      <div class="mt-1 h-1.5 overflow-hidden rounded-full bg-line/60">
        <div class="h-full rounded-full {pctTone(pct)}" style="width:{Math.max(2, pct)}%"></div>
      </div>
    {/if}
    <div class="mt-1 text-[10.5px] text-mute">Compacted early while idle at COMPACT_AT ({fmtTokens(h.compact_at)} tokens).</div>
  </div>
{/if}
