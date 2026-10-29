<script lang="ts">
  import { Laptop, Server, Smartphone, Trash2 } from '@lucide/svelte';
  import { api, type NodeAccess, type TrustedDevice } from '../lib/api';
  import { auth } from '../lib/auth.svelte';
  import { store, toast } from '../lib/store.svelte';
  import { clock } from '../lib/util';

  // Trusted devices (approved once, then the PIN alone) and assistant nodes with their token.
  let devices = $state<TrustedDevice[]>([]);
  let nodes = $state<NodeAccess[]>([]);
  let required = $state(false);

  async function load() {
    try {
      devices = await api.devices();
      const n = await api.nodes();
      nodes = n.nodes;
      required = n.required;
    } catch (e) {
      toast(String(e));
    }
  }
  // on open, and after each approval elsewhere (adds a device or node)
  $effect(() => {
    void store.requests;
    load();
  });

  async function revoke(d: TrustedDevice) {
    const msg = d.current
      ? 'Remove this device? It locks now and needs the PIN plus a new approval.'
      : `Remove ${d.name}? It is signed out and needs the PIN plus a new approval.`;
    if (!confirm(msg)) return;
    try {
      await api.revokeDevice(d.id);
      if (d.current) auth.state = 'locked';
      else load();
    } catch (e) {
      toast(String(e));
    }
  }

  async function revokeNode(n: NodeAccess) {
    if (!n.id || !confirm(`Revoke the token of ${n.name}? It has to be approved again.`)) return;
    try {
      await api.revokeNode(n.id);
      load();
    } catch (e) {
      toast(String(e));
    }
  }

  const icon = (name: string) => (/iPhone|Android|iPad/.test(name) ? Smartphone : Laptop);
  const row = 'flex items-center gap-2.5 px-2.5 py-2';
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">Devices</div>
    <div class="text-[11px] text-mute">A new device needs the PIN and one approval from a device listed here.</div>
  </div>
  <div class="divide-y divide-line rounded-lg border border-line bg-raised">
    {#each devices as d (d.id)}
      {@const Icon = icon(d.name)}
      <div class={row}>
        <Icon size={14} class="shrink-0 text-accent" />
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-1.5 text-[12px]">
            <span class="truncate">{d.name}</span>
            {#if d.current}<span class="shrink-0 rounded-full bg-accent-soft px-1.5 text-[10px] text-accent">this device</span>{/if}
          </div>
          <div class="truncate text-[10.5px] text-mute">added {clock(d.created_at)} · seen {clock(d.last_seen)}</div>
        </div>
        <button class="rounded-md p-1 text-mute hover:bg-line/50 hover:text-danger" title="Remove device" aria-label="Remove {d.name}" onclick={() => revoke(d)}>
          <Trash2 size={13} />
        </button>
      </div>
    {:else}
      <div class="px-2.5 py-2 text-[11px] text-mute">No trusted devices.</div>
    {/each}
  </div>

  <div class="mt-4 mb-2">
    <div class="text-[12.5px] font-medium">Assistant nodes</div>
    <div class="text-[11px] text-mute">
      {required ? 'Nodes need an approved token.' : 'Grace mode: nodes without a token still connect.'}
    </div>
  </div>
  <div class="divide-y divide-line rounded-lg border border-line bg-raised">
    {#each nodes as n (n.name)}
      <div class={row}>
        <Server size={14} class="shrink-0 {n.id ? 'text-accent' : 'text-mute'}" />
        <div class="min-w-0 flex-1">
          <div class="truncate text-[12px]">{n.name}</div>
          <div class="truncate text-[10.5px] {n.id ? 'text-mute' : 'text-busy'}">
            {n.id && n.enrolled_at && n.last_seen ? `token since ${clock(n.enrolled_at)} · seen ${clock(n.last_seen)}` : 'no token yet'}
          </div>
        </div>
        {#if n.id}
          <button class="rounded-md p-1 text-mute hover:bg-line/50 hover:text-danger" title="Revoke token" aria-label="Revoke {n.name}" onclick={() => revokeNode(n)}>
            <Trash2 size={13} />
          </button>
        {/if}
      </div>
    {:else}
      <div class="px-2.5 py-2 text-[11px] text-mute">No nodes yet.</div>
    {/each}
  </div>
</div>
