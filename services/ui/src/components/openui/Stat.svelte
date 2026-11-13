<script lang="ts">
  import { tone } from '../../lib/openui.svelte';
  let { props }: { props: { label?: string; value?: string | number; hint?: string; tone?: string } } = $props();
</script>

<div class="min-w-24 rounded-lg bg-line/25 px-2.5 py-1.5">
  <div class="text-[10.5px] text-mute">{props.label ?? ''}</div>
  <div class="text-[15px] font-medium {tone(props.tone)}">{props.value ?? ''}</div>
  {#if props.hint}<div class="text-[10.5px] text-mute">{props.hint}</div>{/if}
</div>
