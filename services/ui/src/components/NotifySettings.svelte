<script lang="ts">
  import { Bell, BellOff, Send } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { deviceId, disablePush, enablePush, pushSupported } from '../lib/push';
  import { toast } from '../lib/store.svelte';
  import type { PushEvent, PushSettings } from '../lib/types';

  let { host }: { host: string } = $props();
  let subscribed = $state(false);
  let s = $state<PushSettings | null>(null);
  let busy = $state(false);

  const EVENTS: [PushEvent, string][] = [
    ['message', 'Messages'],
    ['question', 'Questions and buttons'],
    ['agent', 'Subagent finished'],
    ['alert', 'Offline or stuck'],
  ];

  async function load() {
    const r = await api.pushSettings(deviceId, host);
    subscribed = r.subscribed;
    s = r.settings;
  }
  $effect(() => {
    void host;
    load().catch(() => {});
  });

  async function save() {
    if (s && subscribed) s = await api.putPushSettings(deviceId, host, $state.snapshot(s)).catch((e) => (toast(String(e)), s));
  }
  async function toggleDevice() {
    busy = true;
    try {
      if (subscribed) await disablePush();
      else await enablePush();
      await load();
    } catch (e) {
      toast(String(e));
    }
    busy = false;
  }
  function mute(hours: number | null) {
    if (!s) return;
    s.muted_until = hours ? new Date(Date.now() + hours * 3600_000).toISOString() : null;
    save();
  }
  function toggleEvent(ev: PushEvent) {
    if (!s) return;
    s.events = s.events.includes(ev) ? s.events.filter((x) => x !== ev) : [...s.events, ev];
    save();
  }
  async function test() {
    try {
      await api.pushTest(deviceId);
      toast('Test notification sent');
    } catch (e) {
      toast(String(e));
    }
  }
  const muted = $derived(s?.muted_until && new Date(s.muted_until).getTime() > Date.now() ? new Date(s.muted_until) : null);
  const time = 'rounded-md border border-line bg-panel px-1.5 py-0.5 text-[12px]';
</script>

<div class="space-y-3">
  <div>
    <div class="text-[12.5px] font-medium">Notifications</div>
    <div class="text-[11px] text-mute">Per device. Nothing is pushed while this host is open and focused here.</div>
  </div>
  {#if !pushSupported()}
    <p class="rounded-lg bg-line/40 px-3 py-2 text-[11.5px] text-mute">
      Push is not available in this browser. On iPhone or iPad, add Agent Hub to the Home Screen first and open it from there.
    </p>
  {:else}
    <div class="flex flex-wrap gap-1.5">
      <button class="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-[12px] hover:bg-line/40 disabled:opacity-50" disabled={busy} onclick={toggleDevice}>
        {#if subscribed}<BellOff size={13} /> Disable on this device{:else}<Bell size={13} /> Enable on this device{/if}
      </button>
      {#if subscribed}
        <button class="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-[12px] hover:bg-line/40" onclick={test}>
          <Send size={13} /> Send test notification
        </button>
      {/if}
    </div>
  {/if}

  {#if subscribed && s}
    <div class="space-y-2.5 rounded-lg border border-line bg-raised p-3">
      <label class="flex items-center gap-2 text-[12px]">
        <input type="checkbox" class="accent-[var(--accent)]" bind:checked={s.enabled} onchange={save} />
        Notify me about <b>{host}</b>
      </label>
      {#if s.enabled}
        <div class="grid grid-cols-2 gap-1.5">
          {#each EVENTS as [ev, label] (ev)}
            <label class="flex items-center gap-2 text-[11.5px] text-mute">
              <input type="checkbox" class="accent-[var(--accent)]" checked={s.events.includes(ev)} onchange={() => toggleEvent(ev)} />
              {label}
            </label>
          {/each}
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-[11.5px]">
          <span class="text-mute">Mute</span>
          {#each [1, 8, 24] as h (h)}
            <button class="rounded-md border border-line px-2 py-0.5 hover:bg-line/40" onclick={() => mute(h)}>{h}h</button>
          {/each}
          {#if muted}
            <span class="text-busy">until {muted.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
            <button class="text-accent underline" onclick={() => mute(null)}>unmute</button>
          {/if}
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-[11.5px]">
          <span class="text-mute">Quiet hours</span>
          <input type="time" class={time} bind:value={s.quiet_start} onchange={save} />
          <span class="text-mute">to</span>
          <input type="time" class={time} bind:value={s.quiet_end} onchange={save} />
          {#if s.quiet_start || s.quiet_end}
            <button class="text-accent underline" onclick={() => { s!.quiet_start = null; s!.quiet_end = null; save(); }}>clear</button>
          {/if}
        </div>
      {/if}
    </div>
  {/if}
</div>
