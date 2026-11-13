<script lang="ts">
  let { props }: { props: { label?: string; value?: number } } = $props();
  const pct = $derived(Math.max(0, Math.min(100, Number(props.value) || 0)));
</script>

<div class="text-[11.5px]">
  <div class="mb-0.5 flex justify-between text-mute"><span>{props.label ?? ''}</span><span>{Math.round(pct)}%</span></div>
  <div class="h-1.5 overflow-hidden rounded-full bg-line/50"><div class="h-full rounded-full bg-accent/70" style="width: {pct}%"></div></div>
</div>
