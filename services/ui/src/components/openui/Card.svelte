<script lang="ts">
  import type { Snippet } from 'svelte';
  let { props, renderNode }: { props: { title?: string; children?: unknown }; renderNode: Snippet<[unknown]> } = $props();
</script>

<div class="rounded-xl border border-line bg-panel/60 px-3 py-2">
  {#if props.title}<div class="mb-1 text-[12.5px] font-medium">{props.title}</div>{/if}
  {#if props.children}<div class="flex flex-col gap-1.5">{@render renderNode(props.children)}</div>{/if}
</div>
