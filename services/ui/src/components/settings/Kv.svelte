<script lang="ts">
  let { label, value, mono = false }: { label: string; value: unknown; mono?: boolean } = $props();
</script>

{#if value !== undefined && value !== null && value !== ''}
  <div class="flex items-baseline gap-3 py-1 text-[12px]">
    <span class="w-24 shrink-0 text-[11px] text-mute">{label}</span>
    <span class="min-w-0 flex-1 truncate {mono ? 'font-mono text-[11.5px]' : ''}" title={String(value)}>{value}</span>
  </div>
{/if}
