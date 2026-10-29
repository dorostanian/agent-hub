<script lang="ts">
  import { bars } from '../lib/effort';
  // five rising bars, the first `bars(level)` filled
  let { level, size = 12, class: cls = '' }: { level: string | null | undefined; size?: number; class?: string } = $props();
  const n = $derived(bars(level));
</script>

<svg width={size} height={size} viewBox="0 0 12 12" class={cls} aria-hidden="true">
  {#each [0, 1, 2, 3, 4] as i (i)}
    <rect x={0.5 + i * 2.3} y={10 - (i + 1) * 1.8} width="1.6" height={(i + 1) * 1.8 + 1} rx="0.6" fill="currentColor" opacity={i < n ? 1 : 0.22} />
  {/each}
</svg>
