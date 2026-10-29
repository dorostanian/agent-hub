<script lang="ts">
  import { Hourglass } from '@lucide/svelte';
  let { state, online = true }: { state: string; online?: boolean } = $props();
  const label = $derived(online ? state : 'offline');
  const tone = $derived(
    !online
      ? 'text-mute bg-line/60'
      : state === 'busy' || state === 'working'
        ? 'text-busy bg-busy/15'
        : state === 'compacting'
          ? 'text-compact bg-compact/15'
          : state === 'idle'
            ? 'text-idle bg-idle/15'
            : state === 'waiting'
              ? 'text-mute bg-line/60'
            : 'text-mute bg-line/60',
  );
</script>

<span class="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium {tone}">
  {#if online && state === 'waiting'}
    <Hourglass size={10} />
  {:else}
    <span class="relative flex size-1.5">
      {#if online && state !== 'idle' && state !== 'unknown'}
        <span class="absolute inline-flex size-full animate-ping rounded-full bg-current opacity-60"></span>
      {/if}
      <span class="relative inline-flex size-1.5 rounded-full bg-current"></span>
    </span>
  {/if}
  {label}
</span>
