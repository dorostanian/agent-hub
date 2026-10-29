<script lang="ts">
  import { CircleAlert, Info } from '@lucide/svelte';
  import type { Snippet } from 'svelte';

  let { tone = 'mute', children }: { tone?: 'mute' | 'danger' | 'busy'; children: Snippet } = $props();
  const cls = { mute: 'border-line text-mute', danger: 'border-danger/40 bg-danger/5 text-danger', busy: 'border-busy/40 bg-busy/5 text-busy' };
</script>

<div class="flex items-start gap-2 rounded-lg border px-2.5 py-2 text-[11.5px] leading-snug {cls[tone]}">
  {#if tone === 'mute'}<Info size={13} class="mt-px shrink-0" />{:else}<CircleAlert size={13} class="mt-px shrink-0" />{/if}
  <div class="min-w-0 flex-1">{@render children()}</div>
</div>
