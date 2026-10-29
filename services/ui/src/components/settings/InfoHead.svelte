<script lang="ts">
  import { RefreshCw } from '@lucide/svelte';
  import { ago, type InfoPart } from '../../lib/hostinfo';
  import { panel, refresh } from '../../lib/settings.svelte';
  import { store } from '../../lib/store.svelte';

  let { name, title, parts, at, hint = '' }: { name: string; title: string; parts: InfoPart[]; at?: string; hint?: string } =
    $props();
  const busy = $derived(parts.some((p) => panel.refreshing[name]?.includes(p)));
  const online = $derived(store.hosts.find((h) => h.name === name)?.online ?? false);
</script>

<div class="mb-2.5 flex items-start gap-2">
  <div class="min-w-0 flex-1">
    <div class="text-[12.5px] font-medium">{title}</div>
    <div class="text-[11px] text-mute">
      {hint}{hint ? ' · ' : ''}updated {ago(at, store.now)}{online ? '' : ' · host offline, a refresh waits 2 min'}
    </div>
  </div>
  <button
    class="flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-accent hover:bg-accent-soft disabled:opacity-60"
    disabled={busy}
    onclick={() => refresh(name, parts)}
  ><RefreshCw size={12} class={busy ? 'animate-spin' : ''} /> {busy ? 'Checking' : 'Refresh'}</button>
</div>
