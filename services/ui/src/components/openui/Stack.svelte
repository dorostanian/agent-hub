<script lang="ts">
  import type { Snippet } from 'svelte';
  let { props, renderNode }: { props: { children?: unknown; direction?: 'row' | 'column' }; renderNode: Snippet<[unknown]> } = $props();
</script>

<div class="flex gap-2 {props.direction === 'row' ? 'flex-row flex-wrap items-start' : 'flex-col'}">
  {#if props.children}{@render renderNode(props.children)}{/if}
</div>
