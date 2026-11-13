<script lang="ts">
  let { props }: { props: { columns?: string[]; rows?: unknown[][] } } = $props();
</script>

<div class="overflow-x-auto">
  <table class="text-[12px]">
    {#if props.columns?.length}<thead><tr>{#each props.columns as c}<th class="px-2 py-0.5 text-left font-medium text-mute">{c}</th>{/each}</tr></thead>{/if}
    <tbody>
      {#each props.rows ?? [] as r}<tr class="border-t border-line/60">{#each r as c}<td class="px-2 py-0.5">{String(c ?? '')}</td>{/each}</tr>{/each}
    </tbody>
  </table>
</div>
