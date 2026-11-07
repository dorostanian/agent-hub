<script lang="ts">
  import { Check, KeyRound, Laptop, Server, ShieldAlert, Smartphone, X } from '@lucide/svelte';
  import { api, type RootRequest } from '../lib/api';
  import type { AccessRequest } from '../lib/auth.svelte';
  import { argvText } from '../lib/roothelper';
  import { store, toast } from '../lib/store.svelte';
  import { elapsed, ts } from '../lib/util';

  // New devices (right PIN, first time) and nodes with a new token, waiting for a yes from a
  // device that is already signed in. Live over the event stream; expired ones drop out.
  const live = $derived(store.requests.filter((r) => r.status === 'pending' && ts(r.expires_at) > store.now));
  let busy = $state<number | null>(null);

  const mobile = (name: string) => /iPhone|Android|iPad/.test(name);
  const ago = (iso: string) => (store.now - ts(iso) < 60_000 ? 'just now' : `${elapsed(iso, store.now).split(' ')[0]} ago`);

  // root helper: an allowlisted command the assistant asked to run as root; Approve needs the PIN
  const root = $derived(store.rootRequests.filter((r) => r.status === 'pending' && ts(r.expires_at) > store.now));
  let pins = $state<Record<number, string>>({});
  let rootBusy = $state<number | null>(null);

  async function answerRoot(r: RootRequest, verdict: 'approve' | 'deny') {
    rootBusy = r.id;
    try {
      if (verdict === 'approve') await api.approveRoot(r.id, pins[r.id] ?? '');
      else await api.denyRoot(r.id);
      store.rootRequests = store.rootRequests.filter((x) => x.id !== r.id);
      toast(verdict === 'approve' ? `${r.label} approved on ${r.host}` : `${r.label} denied`);
    } catch (e) {
      toast(/ 403 /.test(String(e)) ? 'Wrong PIN' : String(e));
      pins[r.id] = '';
    }
    rootBusy = null;
  }

  async function answer(r: AccessRequest, verdict: 'approve' | 'deny') {
    busy = r.id;
    try {
      await api.answerRequest(r.id, verdict);
      store.requests = store.requests.filter((x) => x.id !== r.id);
      toast(verdict === 'approve' ? `${r.name} approved` : `${r.name} denied`);
    } catch (e) {
      toast(String(e));
    }
    busy = null;
  }
</script>

{#if live.length || root.length}
  <div class="safe-top-gap-sm pointer-events-none fixed inset-x-0 top-0 z-[55] flex flex-col items-center gap-2 px-3">
    {#each live as r (r.id)}
      <div
        class="pointer-events-auto w-full max-w-sm rounded-xl border border-busy/40 bg-panel p-3 shadow-lg"
        role="alertdialog"
        aria-label="Access request #{r.id}"
      >
        <div class="flex items-center gap-1.5 text-[11px] font-medium text-busy">
          <ShieldAlert size={13} />
          {r.kind === 'node' ? 'New assistant node wants access' : 'New device wants access'}
          <span class="ml-auto font-mono font-normal text-mute">#{r.id}</span>
        </div>
        <div class="mt-2 flex items-center gap-2.5">
          <span class="flex size-8 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
            {#if r.kind === 'node'}<Server size={15} />{:else if mobile(r.name)}<Smartphone size={15} />{:else}<Laptop size={15} />{/if}
          </span>
          <div class="min-w-0 flex-1">
            <div class="truncate text-[12.5px] font-medium">{r.name}</div>
            <div class="truncate text-[11px] text-mute">{r.origin} · {ago(r.created_at)}</div>
          </div>
        </div>
        <div class="mt-2.5 grid grid-cols-2 gap-2">
          <button
            class="flex items-center justify-center gap-1 rounded-lg border border-line px-2 py-1.5 text-[12px] text-danger hover:bg-line/40 disabled:opacity-40"
            disabled={busy === r.id}
            onclick={() => answer(r, 'deny')}
          >
            <X size={13} /> Deny
          </button>
          <button
            class="flex items-center justify-center gap-1 rounded-lg bg-accent px-2 py-1.5 text-[12px] text-panel disabled:opacity-40"
            disabled={busy === r.id}
            onclick={() => answer(r, 'approve')}
          >
            <Check size={13} /> Approve
          </button>
        </div>
      </div>
    {/each}
    {#each root as r (r.id)}
      <div
        class="pointer-events-auto w-full max-w-sm rounded-xl border border-danger/40 bg-panel p-3 shadow-lg"
        role="alertdialog"
        aria-label="Root request r{r.id}"
      >
        <div class="flex items-center gap-1.5 text-[11px] font-medium text-danger">
          <KeyRound size={13} />
          {r.host} asks to run as root
          <span class="ml-auto font-mono font-normal text-mute">r{r.id}</span>
        </div>
        <div class="mt-2 text-[12.5px] font-medium">{r.label}</div>
        <code class="mt-1 block rounded-md bg-line/40 px-2 py-1 font-mono text-[11px] break-all">{argvText(r.argv)}</code>
        {#if r.reason}<div class="mt-1 text-[11px] text-mute">{r.reason}</div>{/if}
        <div class="mt-0.5 text-[10.5px] text-mute">{ago(r.created_at)} · allowlisted on the host, runs once</div>
        <form class="mt-2.5 grid grid-cols-[1fr_auto_auto] gap-2" onsubmit={(e) => (e.preventDefault(), answerRoot(r, 'approve'))}>
          <input
            class="min-w-0 rounded-lg border border-line bg-raised px-2 py-1.5 text-center font-mono text-[12px] tracking-widest"
            type="password"
            inputmode="numeric"
            autocomplete="off"
            maxlength="4"
            placeholder="PIN"
            aria-label="PIN to approve r{r.id}"
            bind:value={pins[r.id]}
          />
          <button
            type="button"
            class="flex items-center justify-center gap-1 rounded-lg border border-line px-2 py-1.5 text-[12px] text-danger hover:bg-line/40 disabled:opacity-40"
            disabled={rootBusy === r.id}
            onclick={() => answerRoot(r, 'deny')}
          >
            <X size={13} /> Deny
          </button>
          <button
            type="submit"
            class="flex items-center justify-center gap-1 rounded-lg bg-accent px-2 py-1.5 text-[12px] text-panel disabled:opacity-40"
            disabled={rootBusy === r.id || !/^[0-9]{4}$/.test(pins[r.id] ?? '')}
          >
            <Check size={13} /> Approve
          </button>
        </form>
      </div>
    {/each}
  </div>
{/if}
