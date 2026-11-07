<script lang="ts">
  import { Bell, BellOff, Copy, KeyRound, Laptop, LoaderCircle, MonitorSmartphone, Plus, Send, Server, Smartphone, Trash2 } from '@lucide/svelte';
  import { api, type NodeAccess, type TrustedDevice } from '../lib/api';
  import { auth } from '../lib/auth.svelte';
  import { deviceId, disablePush, enablePush, pushSupported } from '../lib/push';
  import { store, toast } from '../lib/store.svelte';
  import { installCommand } from '../lib/roothelper';
  import { clock, copy } from '../lib/util';
  import { uaShort } from '../lib/ua';
  import JoinNode from './JoinNode.svelte';

  // Trusted devices (approved once, then the PIN alone) and assistant nodes with their token.
  let devices = $state<TrustedDevice[]>([]);
  let nodes = $state<NodeAccess[]>([]);
  let required = $state(false);
  let joining = $state(false);

  // Web Push on this browser: one switch for every assistant (each assistant's own checkbox is in its Chat settings).
  let pushDevices = $state<Awaited<ReturnType<typeof api.pushDevices>>>([]);
  let pushBusy = $state(false);
  let testing = $state(false);
  let pushResult = $state<{ ok: boolean; text: string } | null>(null);
  const pushOn = $derived(pushDevices.some((d) => d.device_id === deviceId));

  // root helper: the hub's public key, in the install command for a host
  let rootKey = $state('');
  api.rootKey().then((r) => (rootKey = r.key)).catch(() => {});

  async function copyInstall() {
    if (await copy(installCommand(rootKey))) toast('Copied');
  }

  async function loadPush() {
    pushDevices = await api.pushDevices().catch(() => []);
  }

  async function load() {
    try {
      devices = await api.devices();
      const n = await api.nodes();
      nodes = n.nodes;
      required = n.required;
    } catch (e) {
      toast(String(e));
    }
    loadPush();
  }

  async function togglePush() {
    pushBusy = true;
    try {
      if (pushOn) await disablePush();
      else await enablePush();
      await loadPush();
    } catch (e) {
      toast(String(e));
    }
    pushBusy = false;
  }

  async function testPush() {
    testing = true;
    pushResult = null;
    try {
      const r = await api.pushTest(deviceId);
      pushResult = { ok: true, text: `Sent${r.status ? ` (${r.status})` : ''}, check your notifications` };
    } catch (e) {
      pushResult = { ok: false, text: String(e).replace(/^Error: /, '') };
      await loadPush();
    }
    testing = false;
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
    <div class="text-[12.5px] font-medium">Notifications on this device</div>
    <div class="text-[11px] text-mute">Covers every assistant. Nothing is pushed while this host is open and focused here.</div>
  </div>
  {#if !pushSupported()}
    <p class="rounded-lg bg-line/40 px-3 py-2 text-[11.5px] text-mute">
      Push is not available in this browser. On iPhone or iPad, add Agent Hub to the Home Screen first and open it from there.
    </p>
  {:else}
    <div class="flex flex-wrap gap-1.5">
      <button class="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-[12px] hover:bg-line/40 disabled:opacity-50" disabled={pushBusy} onclick={togglePush}>
        {#if pushOn}<BellOff size={13} /> Disable on this device (all assistants){:else}<Bell size={13} /> Enable on this device (all assistants){/if}
      </button>
      {#if pushOn}
        <button class="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-[12px] hover:bg-line/40 disabled:opacity-50" disabled={testing} onclick={testPush}>
          {#if testing}<LoaderCircle size={13} class="animate-spin" />{:else}<Send size={13} />{/if} Send test notification
        </button>
      {/if}
    </div>
    {#if pushResult}
      <p class="mt-1.5 text-[11.5px] {pushResult.ok ? 'text-idle' : 'text-danger'}">{pushResult.text}</p>
    {/if}
  {/if}
  {#if pushDevices.length}
    <div class="mt-2 space-y-1">
      <div class="text-[10.5px] font-medium tracking-wide text-mute uppercase">Registered devices</div>
      {#each pushDevices as d (d.device_id)}
        <div class="flex items-center gap-2 text-[11.5px] text-mute">
          <MonitorSmartphone size={13} class="shrink-0" />
          <span class="text-ink">{uaShort(d.label)}</span>
          {#if d.device_id === deviceId}<span class="rounded-full bg-accent-soft px-1.5 text-[10px] text-accent">this device</span>{/if}
          <span class="ml-auto shrink-0 text-[10.5px]">{d.service ?? ''}{d.created_at ? ` · ${clock(d.created_at)}` : ''}</span>
        </div>
      {/each}
    </div>
  {/if}

  <div class="mt-4 mb-2 flex items-start gap-2">
    <div class="min-w-0 flex-1">
      <div class="text-[12.5px] font-medium">Assistant nodes</div>
      <div class="text-[11px] text-mute">
        {required ? 'Nodes need an approved token.' : 'Grace mode: nodes without a token still connect.'}
      </div>
    </div>
    <button
      class="shrink-0 rounded-md border border-line p-1 text-mute hover:bg-line/40 hover:text-accent"
      title="Add a node: setup steps for the coding agent"
      aria-label="Add a node"
      onclick={() => (joining = true)}
    >
      <Plus size={13} />
    </button>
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

  {#if rootKey}
    <div class="mt-4 mb-2">
      <div class="flex items-center gap-1.5 text-[12.5px] font-medium"><KeyRound size={13} class="text-accent" /> Root helper</div>
      <div class="text-[11px] text-mute">
        Lets an assistant run allowlisted commands as root, each after you approve it here with the PIN. Install once on the host, in the agent-hub folder:
      </div>
    </div>
    <div class="flex items-start gap-2 rounded-lg border border-line bg-raised px-2.5 py-2">
      <code class="min-w-0 flex-1 font-mono text-[11px] break-all">{installCommand(rootKey)}</code>
      <button class="shrink-0 rounded-md p-1 text-mute hover:bg-line/50 hover:text-accent" title="Copy" aria-label="Copy install command" onclick={copyInstall}>
        <Copy size={13} />
      </button>
    </div>
    <div class="mt-1 text-[10.5px] text-mute">
      Add commands as root in /usr/local/lib/agent-hub-root/config.json. Remove with task root-helper:uninstall.
    </div>
  {/if}
</div>

{#if joining}<JoinNode onclose={() => (joining = false)} />{/if}
