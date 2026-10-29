<script lang="ts" module>
  import { BookOpen, ChartLine, CircleCheck, Globe, House, Landmark } from '@lucide/svelte';

  const ICONS = { home: House, chart: ChartLine, bank: Landmark, check: CircleCheck, book: BookOpen, globe: Globe };
  export const APP_ICONS = Object.keys(ICONS);
</script>

<script lang="ts">
  let { name = 'globe', size = 18, class: cls = '' }: { name?: string; size?: number; class?: string } = $props();
  const Cmp = $derived(ICONS[name as keyof typeof ICONS] ?? Globe);
</script>

<Cmp {size} class={cls} strokeWidth={1.75} />
