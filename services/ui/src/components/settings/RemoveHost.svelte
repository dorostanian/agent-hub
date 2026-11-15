<script lang="ts">
  import { Trash2 } from '@lucide/svelte';
  import { canRemove, removeNote } from '../../lib/removehost';
  import { removeHost, store } from '../../lib/store.svelte';
  import type { Host } from '../../lib/types';

  let { host }: { host: Host } = $props();
  let asking = $state(false);
  let typed = $state('');
  let busy = $state(false);

  async function remove() {
    if (busy || !canRemove(host, typed)) return;
    busy = true;
    const ok = await removeHost(host.name, host.online);
    busy = false;
    if (ok && !store.hosts.length) store.settings = false;
  }
</script>

<div class="rounded-lg border border-danger/25 p-2.5">
  <div class="flex items-center gap-2">
    <div class="flex-1">
      <div class="text-[12.5px] font-medium">Remove from hub</div>
      <div class="text-[11px] text-mute">Take this assistant off the hub and revoke its node token.</div>
    </div>
    {#if !asking}
      <button
        class="flex items-center gap-1.5 rounded-lg border border-danger/30 px-2.5 py-1.5 text-[12px] font-medium text-danger hover:bg-danger/12"
        onclick={() => { asking = true; typed = ''; }}
      ><Trash2 size={13} /> Remove</button>
    {/if}
  </div>
  {#if asking}
    <p class="mt-2 text-[11.5px] break-words {host.online ? 'text-danger' : 'text-mute'}">{removeNote(host)}</p>
    {#if host.online}
      <input
        class="mt-2 w-full rounded-md border border-line bg-panel px-2 py-1 font-mono text-[12px] outline-none focus:border-danger/60"
        bind:value={typed}
        placeholder="Type {host.name} to confirm"
        aria-label="Type the host name to confirm"
      />
    {/if}
    <div class="mt-2 flex justify-end gap-2">
      <button class="rounded-lg border border-line px-3 py-1.5 text-[12px] text-mute hover:text-ink" onclick={() => (asking = false)}>Cancel</button>
      <button
        class="flex items-center gap-1 rounded-lg bg-danger px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40"
        disabled={busy || !canRemove(host, typed)}
        onclick={remove}
      ><Trash2 size={12} /> Remove {host.name}</button>
    </div>
  {/if}
</div>
