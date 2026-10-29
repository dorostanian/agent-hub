<script lang="ts">
  import { CircleCheck, CircleDashed, KeyRound, RefreshCw } from '@lucide/svelte';
  import { api } from '../lib/api';
  import type { SecretsStatus } from '../lib/readaloud';
  import { clock } from '../lib/util';

  // names, refs and set/missing only: the hub never sends a value
  let st = $state<SecretsStatus | null>(null);
  let error = $state('');
  let busy = $state(false);

  async function load() {
    busy = true;
    try {
      st = await api.secrets();
      error = '';
    } catch (e) {
      error = String(e);
    }
    busy = false;
  }
  $effect(() => {
    load();
  });
</script>

<div>
  <div class="mb-2 flex items-start gap-2">
    <div class="min-w-0">
      <div class="text-[12.5px] font-medium">Secrets</div>
      <div class="text-[11px] text-mute">
        From 1Password{#if st}, vault <b class="font-medium">{st.vault}</b>, item <b class="font-medium">{st.item}</b>{/if}. Values stay on the hub.
      </div>
    </div>
    <button class="ml-auto shrink-0 rounded-md p-1 text-mute hover:bg-line/50 hover:text-ink disabled:opacity-40" disabled={busy} onclick={load} aria-label="Refresh secrets" title="Refresh">
      <RefreshCw size={13} class={busy ? 'animate-spin' : ''} />
    </button>
  </div>
  {#if error}
    <div class="rounded-lg border border-line bg-raised px-2.5 py-1.5 text-[11px] text-danger">{error}</div>
  {:else if st}
    <div class="divide-y divide-line rounded-lg border border-line bg-raised">
      {#each st.items as s (s.env)}
        <div class="flex items-center gap-2 px-2.5 py-1.5">
          <KeyRound size={13} strokeWidth={1.75} class="shrink-0 text-accent" />
          <div class="min-w-0 flex-1">
            <div class="truncate font-mono text-[11.5px]">{s.env}</div>
            <div class="truncate font-mono text-[10px] text-mute" title={s.ref}>{s.ref}</div>
          </div>
          {#if s.set}
            <span class="flex shrink-0 items-center gap-1 rounded-full bg-idle/15 px-2 py-0.5 text-[10.5px] text-idle"><CircleCheck size={11} /> set</span>
          {:else}
            <span class="flex shrink-0 items-center gap-1 rounded-full bg-busy/15 px-2 py-0.5 text-[10.5px] text-busy"><CircleDashed size={11} /> missing</span>
          {/if}
        </div>
      {:else}
        <div class="px-2.5 py-1.5 text-[11px] text-mute">No names in <code>services/hub/secrets.list</code>.</div>
      {/each}
    </div>
    <div class="mt-1.5 text-[11px] text-mute">
      Last sync: {st.synced_at ? clock(st.synced_at) : 'never'} · run <code class="text-[10.5px]">task secrets:sync</code> on the hub after creating or rotating one.
    </div>
  {:else}
    <div class="h-12 animate-pulse rounded-lg bg-line/40"></div>
  {/if}
</div>
