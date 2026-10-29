<script lang="ts">
  import { ArrowDown, ArrowUp, Pin, Plus, ShieldAlert, Trash2, X } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { playBlip, setSoundOn, soundOn } from '../lib/sound';
  import { currentHost, store, toast } from '../lib/store.svelte';
  import type { Command } from '../lib/types';
  import Icon, { ICON_NAMES } from './Icon.svelte';
  import AppsSettings from './AppsSettings.svelte';
  import NotifySettings from './NotifySettings.svelte';

  const host = $derived(currentHost());
  let draft = $state<Command[]>([]);
  let saving = $state(false);

  $effect(() => {
    if (store.settings) draft = structuredClone($state.snapshot(currentHost()?.commands ?? []));
  });

  const valid = $derived(
    draft.every((c) => /^[a-z0-9_-]{1,32}$/.test(c.name)) &&
      new Set(draft.map((c) => c.name)).size === draft.length,
  );

  function move(i: number, d: number) {
    const j = i + d;
    if (j < 0 || j >= draft.length) return;
    [draft[i], draft[j]] = [draft[j], draft[i]];
  }
  function add() {
    draft.push({ name: '', description: '', icon: 'zap', text: '', action: null, confirm: false, args: null, pinned: false });
  }
  async function save() {
    if (!host) return;
    saving = true;
    try {
      await api.putCommands(host.name, draft.map((c) => ({ ...c, args: c.args || null })));
      toast(host.online ? 'Saved, written to the node' : 'Saved, the node gets it when back online');
    } catch (e) {
      toast(String(e));
    }
    saving = false;
  }
  let sound = $state(true);
  $effect(() => {
    if (host) sound = soundOn(host.name);
  });
  function toggleSound(on: boolean) {
    if (!host) return;
    setSoundOn(host.name, on);
    sound = on;
    if (on) playBlip();
  }
  async function voiceReplies(on: boolean) {
    if (host) await api.putPrefs(host.name, { voice_replies: on }).catch((e) => toast(String(e)));
  }
  const field = 'w-full rounded-md border border-line bg-panel px-2 py-1 text-[12px] outline-none focus:border-accent/60';
</script>

{#if store.settings && host}
  <div class="fixed inset-0 z-30 bg-black/20" role="presentation" onclick={() => (store.settings = false)}></div>
  <section class="safe-top fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-line bg-panel shadow-xl md:w-[480px]">
    <div class="flex items-center gap-2 border-b border-line px-4 py-3">
      <h2 class="text-[13px] font-semibold">{host.name} settings</h2>
      <button class="ml-auto rounded-md p-1 text-mute hover:bg-line/50" onclick={() => (store.settings = false)} aria-label="Close"><X size={16} /></button>
    </div>
    <div class="scroll-thin flex-1 space-y-5 overflow-y-auto px-4 py-4">
      <label class="flex items-center gap-3">
        <span class="flex-1">
          <span class="block text-[12.5px] font-medium">Voice replies</span>
          <span class="block text-[11px] text-mute">The node speaks every message from this assistant (TTS_CMD).</span>
        </span>
        <input type="checkbox" class="size-4 accent-[var(--accent)]" checked={!!host.prefs.voice_replies} onchange={(e) => voiceReplies(e.currentTarget.checked)} />
      </label>

      <label class="flex items-center gap-3">
        <span class="flex-1">
          <span class="block text-[12.5px] font-medium">Sound on new message</span>
          <span class="block text-[11px] text-mute">A soft blip when this assistant replies, on this device.</span>
        </span>
        <input type="checkbox" class="size-4 accent-[var(--accent)]" checked={sound} onchange={(e) => toggleSound(e.currentTarget.checked)} />
      </label>

      <NotifySettings host={host.name} />

      <AppsSettings />

      <div>
        <div class="mb-2 flex items-center">
          <div>
            <div class="text-[12.5px] font-medium">Commands</div>
            <div class="text-[11px] text-mute">Stored in this assistant's commands file. Pinned ones show as chips.</div>
          </div>
          <button class="ml-auto flex items-center gap-1 rounded-md px-2 py-1 text-[12px] text-accent hover:bg-accent-soft" onclick={add}><Plus size={13} /> Add</button>
        </div>
        <datalist id="icon-names">{#each ICON_NAMES as n (n)}<option value={n}></option>{/each}</datalist>
        <div class="space-y-2">
          {#each draft as c, i (i)}
            <div class="space-y-1.5 rounded-lg border border-line bg-raised p-2.5">
              <div class="flex items-center gap-1.5">
                <span class="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent"><Icon name={c.icon} /></span>
                <input class="w-20 shrink-0 rounded-md border border-line bg-panel px-1.5 py-1 text-[12px] outline-none focus:border-accent/60" list="icon-names" bind:value={c.icon} placeholder="icon" aria-label="Icon" />
                <span class="text-mute">/</span>
                <input class="{field} min-w-0 font-mono {/^[a-z0-9_-]{1,32}$/.test(c.name) ? '' : 'border-danger/60'}" bind:value={c.name} placeholder="name" aria-label="Name" />
                <button class="rounded p-1 {c.pinned ? 'text-accent' : 'text-mute/60'}" title="Pin as chip" onclick={() => (c.pinned = !c.pinned)}><Pin size={13} /></button>
                <button class="rounded p-1 {c.confirm ? 'text-busy' : 'text-mute/60'}" title="Ask to confirm" onclick={() => (c.confirm = !c.confirm)}><ShieldAlert size={13} /></button>
                <button class="rounded p-1 text-mute hover:text-ink" onclick={() => move(i, -1)} aria-label="Up"><ArrowUp size={13} /></button>
                <button class="rounded p-1 text-mute hover:text-ink" onclick={() => move(i, 1)} aria-label="Down"><ArrowDown size={13} /></button>
                <button class="rounded p-1 text-mute hover:text-danger" onclick={() => draft.splice(i, 1)} aria-label="Delete"><Trash2 size={13} /></button>
              </div>
              <input class={field} bind:value={c.description} placeholder="Description" />
              <div class="flex gap-1.5">
                <select class="w-28 shrink-0 rounded-md border border-line bg-panel px-1.5 py-1 text-[12px] outline-none focus:border-accent/60" bind:value={c.action}>
                  <option value={null}>inject text</option>
                  <option value="interrupt">interrupt</option>
                  <option value="compact">compact</option>
                </select>
                {#if !c.action}
                  <input class="{field} min-w-0 font-mono" bind:value={c.text} placeholder="Text sent to the assistant" />
                {/if}
              </div>
              {#if !c.action}
                <input class={field} bind:value={c.args} placeholder="Optional argument hint (shown when it takes input)" />
              {/if}
            </div>
          {/each}
        </div>
      </div>
    </div>
    <div class="safe-bottom flex items-center gap-2 border-t border-line px-4 pt-2">
      {#if !valid}<span class="text-[11px] text-danger">Names: unique, a-z 0-9 _ -</span>{/if}
      <button class="ml-auto rounded-lg px-3 py-1.5 text-[12px] text-mute hover:bg-line/50" onclick={() => (store.settings = false)}>Close</button>
      <button class="rounded-lg bg-accent px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40" disabled={!valid || saving} onclick={save}>Save</button>
    </div>
  </section>
{/if}
