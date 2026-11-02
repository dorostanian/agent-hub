<script lang="ts">
  import { Gauge, TriangleAlert } from '@lucide/svelte';
  import { store } from '../lib/store.svelte';
  import { bottleneck, resetLabel, usageRows, usageStale, usageTone, type PlanUsage } from '../lib/usage';

  let { plan }: { plan: PlanUsage } = $props();

  const rows = $derived(usageRows(plan, store.now));
  const stale = $derived(usageStale(plan, store.now));
  // the window closest to its limit, as a warning once 20 % or less is left
  const r = $derived(bottleneck(rows));
  const warn = $derived(!!r && r.left <= 20 && !stale);

  let btn: HTMLButtonElement | undefined = $state();
  let pos = $state({ top: 0, left: 0 });
  const W = 224;

  // the popover sits in the top layer (no header clipping): under the chip, inside the viewport
  function place(e: ToggleEvent) {
    if (e.newState !== 'open' || !btn) return;
    const b = btn.getBoundingClientRect();
    pos = { top: Math.round(b.bottom + 6), left: Math.round(Math.max(8, Math.min(b.left, innerWidth - W - 8))) };
  }
</script>

{#if r}
  <button
    bind:this={btn}
    popovertarget="usage-pop"
    class="flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] tabular-nums hover:bg-line/40
      {warn ? (r.left <= 5 ? 'border-danger/40 bg-danger/10' : 'border-busy/40 bg-busy/10') : 'border-line/80'} {usageTone(r.left, stale)}"
    aria-label={`Plan usage: ${r.name} ${r.left}% left, resets ${r.resets}`}
  >
    {#if warn}<TriangleAlert size={11} />{:else}<Gauge size={11} />{/if}
    <span><span class="hidden min-[440px]:inline">{`${r.key} `}</span>{r.left}%</span>
    <span class="hidden md:inline">left · resets {r.resets}</span>
  </button>

  <div
    id="usage-pop"
    popover="auto"
    onbeforetoggle={place}
    class="m-0 rounded-lg border border-line bg-raised p-2.5 text-[11px] text-ink shadow-lg"
    style="inset: auto; width: {W}px"
    style:top="{pos.top}px"
    style:left="{pos.left}px"
  >
    <div class="mb-1.5 text-[10.5px] font-medium tracking-wide text-mute uppercase">Plan usage</div>
    <div class="space-y-2">
      {#each rows as w (w.key)}
        <div>
          <div class="flex items-baseline gap-1.5 tabular-nums">
            <span class={w.key === r.key ? 'font-medium' : ''}>{w.name}</span>
            <span class="ml-auto {usageTone(w.left, stale)}">{w.left}% left</span>
          </div>
          <div class="mt-1 h-1 overflow-hidden rounded-full bg-line/60">
            <div class="h-full rounded-full bg-current {usageTone(w.left, stale)}" style:width="{Math.min(100, w.used)}%"></div>
          </div>
          <div class="mt-0.5 text-[10px] text-mute">resets {w.resets}</div>
        </div>
      {/each}
    </div>
    <div class="mt-2 text-[10px] text-mute/70">{stale ? 'stale, last seen' : 'seen'} {resetLabel(plan.at, store.now)}</div>
  </div>
{/if}
