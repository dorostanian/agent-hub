<script lang="ts">
  import { tone } from '../../lib/openui.svelte';
  let { props }: { props: { text?: string; tone?: string } } = $props();
</script>

<div class="text-[12.5px] leading-snug whitespace-pre-wrap {tone(props.tone)}">{props.text ?? ''}</div>
