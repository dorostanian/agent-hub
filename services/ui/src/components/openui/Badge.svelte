<script lang="ts">
  import { tone } from '../../lib/openui.svelte';
  let { props }: { props: { text?: string; tone?: string } } = $props();
</script>

<span class="inline-block w-fit rounded-full bg-line/40 px-2 py-px text-[11px] {tone(props.tone)}">{props.text ?? ''}</span>
