<script lang="ts">
  import { Activity, Coins, Layers, Users, Wrench } from '@lucide/svelte';
  import { COMPACTS_PER_DAY, COST_DAY_MIN, SPAWNS_PER_HOUR, TONE, compactLevel, costLevel, hostLevel, isOld, spawnLevel, toolsLevel } from '../lib/monitor';
  import { hostLabel } from '../lib/sidebar';
  import { store } from '../lib/store.svelte';
  import { ago } from '../lib/util';

  // Each host's usage_stats from its system push (live via SSE), against the audit limits.
  const DOT = { ok: 'bg-idle', warn: 'bg-busy', bad: 'bg-danger' } as const;
  const usd = (n: number) => `$${n.toFixed(n < 10 ? 2 : 0)}`;
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">Monitor</div>
    <div class="text-[11px] text-mute">
      Usage per assistant, rescanned every 10 min. Alerts: compactions &gt;{COMPACTS_PER_DAY}/day, cost &gt;2x median and ≥${COST_DAY_MIN},
      spawns &gt;{SPAWNS_PER_HOUR}/hour.
    </div>
  </div>
  <div class="space-y-2">
    {#each store.hosts as h (h.name)}
      {@const s = h.system?.usage_stats}
      <div class="rounded-lg border border-line bg-raised p-2.5">
        <div class="flex items-center gap-1.5 text-[12px]">
          <span class="size-1.5 shrink-0 rounded-full {s ? DOT[hostLevel(s)] : 'bg-mute/40'}"></span>
          <span class="truncate font-medium">{hostLabel(h)}</span>
          {#if s}
            <span class="ml-auto shrink-0 text-[10.5px] {isOld(s, store.minute) ? 'text-busy' : 'text-mute'}" title={s.at}>{ago(s.at, store.minute)}</span>
          {:else}
            <span class="ml-auto shrink-0 text-[10.5px] text-mute">no data</span>
          {/if}
        </div>
        {#if s}
          <div class="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] sm:grid-cols-4">
            <div class="flex items-center gap-1" title="Estimated cost today vs the 14 day median">
              <Coins size={12} class="shrink-0 text-mute" />
              <span class={TONE[costLevel(s)]}>{usd(s.cost_day)}</span>
              <span class="text-mute">/ {usd(s.cost_median)} med</span>
            </div>
            {#if s.cost_credits != null}
              <div class="flex items-center gap-1" title={`Estimated spend on usage credits since the weekly limit was hit (${s.credits_since?.slice(0, 16).replace('T', ' ')}), from local transcripts at list price; credit balance is not available`}>
                <Coins size={12} class="shrink-0 text-busy" />
                <span class="text-busy">{usd(s.cost_credits)}</span>
                <span class="text-mute">credits</span>
              </div>
            {/if}
            {#if s.cost_month != null}
              <div class="flex items-center gap-1" title="Estimated cost this month so far (local transcripts, list price)">
                <Coins size={12} class="shrink-0 text-mute" />
                <span>{usd(s.cost_month)}</span>
                <span class="text-mute">month</span>
              </div>
            {/if}
            <div class="flex items-center gap-1" title="Compactions today">
              <Layers size={12} class="shrink-0 text-mute" />
              <span class={TONE[compactLevel(s)]}>{s.compactions_day ?? '–'}</span>
              <span class="text-mute">compacts</span>
            </div>
            <div class="flex items-center gap-1" title="Subagent spawns this hour / most in one hour over 24 h">
              <Users size={12} class="shrink-0 text-mute" />
              <span class={TONE[spawnLevel(s.spawns_hour)]}>{s.spawns_hour}</span>
              <span class="text-mute">/h ·</span>
              <span class={TONE[spawnLevel(s.spawns_hour_max)]}>{s.spawns_hour_max}</span>
              <span class="text-mute">max</span>
            </div>
            <div class="flex items-center gap-1" title="Tool calls per main turn, p90 over 24 h ({s.turns} turns, {s.turns_over_6} over 6)">
              <Wrench size={12} class="shrink-0 text-mute" />
              <span class={TONE[toolsLevel(s)]}>{s.tools_per_turn_p90}</span>
              <span class="text-mute">p90 · {s.turns} turns</span>
            </div>
          </div>
        {/if}
      </div>
    {:else}
      <div class="flex items-center gap-1.5 text-[11px] text-mute"><Activity size={12} /> No assistants yet.</div>
    {/each}
  </div>
</div>
