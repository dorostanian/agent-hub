<script lang="ts">
  import { ArrowDown, ArrowUp, OctagonX, Pin, Plus, RotateCcw, ShieldAlert, Trash2 } from '@lucide/svelte';
  import { tick, untrack } from 'svelte';
  import { api } from '../../lib/api';
  import { NAME_RE, cleanCommands, draftKey, isBlank, newCommand, validCommands } from '../../lib/commands';
  import { openui, setOpenui } from '../../lib/openui.svelte';
  import { playBlip, setSoundOn, soundOn } from '../../lib/sound';
  import { control, interrupt, restartSession, store, toast } from '../../lib/store.svelte';
  import type { Command, Host } from '../../lib/types';
  import Icon, { ICON_NAMES } from '../Icon.svelte';
  import NotifySettings from '../NotifySettings.svelte';
  import RemoveHost from './RemoveHost.svelte';

  let { host }: { host: Host } = $props();
  let draft = $state<Command[]>([]);
  let saving = $state(false);

  let picking = $state<number | null>(null);

  // load the draft when the panel opens or the host changes, not on every host update
  let loaded: string | null = null;
  $effect(() => {
    const key = draftKey(store.settings, host.name);
    if (key === loaded) return;
    loaded = key;
    picking = null;
    if (key) draft = untrack(() => structuredClone($state.snapshot(host.commands ?? [])));
  });

  const valid = $derived(validCommands(cleanCommands(draft)));

  function move(i: number, d: number) {
    const j = i + d;
    if (j < 0 || j >= draft.length) return;
    [draft[i], draft[j]] = [draft[j], draft[i]];
    picking = null;
  }
  async function add() {
    draft.unshift(newCommand());
    picking = null;
    await tick();
    const el = document.getElementById('cmd-name-0') as HTMLInputElement | null;
    el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    el?.focus();
  }
  function remove(i: number) {
    draft.splice(i, 1);
    picking = null;
  }
  async function save() {
    saving = true;
    try {
      const clean = cleanCommands(draft);
      await api.putCommands(host.name, clean);
      draft = clean;
      toast(host.online ? 'Saved, written to the node' : 'Saved, the node gets it when back online');
    } catch (e) {
      toast(String(e));
    }
    saving = false;
  }
  let sound = $state(true);
  $effect(() => {
    sound = soundOn(host.name);
  });
  function toggleSound(on: boolean) {
    setSoundOn(host.name, on);
    sound = on;
    if (on) playBlip();
  }
  async function voiceReplies(on: boolean) {
    await api.putPrefs(host.name, { voice_replies: on }).catch((e) => toast(String(e)));
  }
  const caps = $derived(host.capabilities);
  const providerNames: Record<string, string> = { claude: 'Claude Code', opencode: 'OpenCode', codex: 'Codex', copilot: 'GitHub Copilot' };
  type Provider = 'claude' | 'opencode' | 'codex' | 'copilot';
  function switchProvider(provider: string) {
    if (provider === caps?.agent) return;
    if (confirm(`Switch ${host.name} to ${providerNames[provider]}? This stops the current turn. Each provider keeps its own conversation.`))
      control('provider', { provider }, host.name);
  }
  const field = 'w-full rounded-md border border-line bg-panel px-2 py-1 text-[12px] outline-none focus:border-accent/60';
</script>

<div class="scroll-thin flex-1 space-y-5 overflow-y-auto px-4 py-4">
  <div>
    <div class="text-[12.5px] font-medium">Session</div>
    {#if caps?.providers?.length}
      <label class="my-2 flex items-center gap-2 text-[12px]">Provider
        <select class={field} value={caps.agent ?? 'claude'} onchange={(e) => { switchProvider(e.currentTarget.value); e.currentTarget.value = caps?.agent ?? 'claude'; }}>
          {#each ['claude', 'opencode', 'codex', 'copilot'] as provider}
            <option value={provider} disabled={!caps.providers.includes(provider as Provider)}>{providerNames[provider]}{caps.providers.includes(provider as Provider) ? '' : ' (not installed)'}</option>
          {/each}
        </select>
      </label>
    {/if}
    <div class="text-[11px] text-mute">Interrupt stops the current turn (Ctrl/Cmd+Shift+I). Restart relaunches the agent in its tmux pane on the same chat.</div>
    <div class="mt-2 flex gap-1.5">
      <button
        class="flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[12px] font-medium transition-colors disabled:opacity-40
          {host.master_state === 'busy' ? 'border-danger/30 bg-danger/12 text-danger hover:bg-danger/20' : 'border-line text-mute hover:bg-line/50 hover:text-ink'}"
        onclick={() => interrupt(host.name)}
      ><OctagonX size={14} /> Interrupt</button>
      <button
        class="flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-[12px] font-medium text-mute transition-colors hover:bg-line/50 hover:text-ink disabled:opacity-40"
        disabled={!host.online}
        title={host.online ? 'Restart the session' : 'Offline'}
        onclick={() => restartSession(host.name)}
      ><RotateCcw size={14} /> Restart session</button>
    </div>
  </div>

  <label class="flex items-center gap-3">
    <span class="flex-1">
      <span class="block text-[12.5px] font-medium">Voice replies</span>
      <span class="block text-[11px] text-mute">Every message from this assistant gets a spoken copy (Gemini on the hub, else the node's TTS_CMD).</span>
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

  <label class="flex items-center gap-3">
    <span class="flex-1">
      <span class="block text-[12.5px] font-medium">OpenUI in messages</span>
      <span class="block text-[11px] text-mute">Draw an assistant's openui block as cards, stats and tables, on this device. Off shows it as code.</span>
    </span>
    <input type="checkbox" class="size-4 accent-[var(--accent)]" checked={openui.on} onchange={(e) => setOpenui(e.currentTarget.checked)} />
  </label>

  <NotifySettings host={host.name} />

  <div>
    <div class="mb-2 flex items-center">
      <div>
        <div class="text-[12.5px] font-medium">Commands</div>
        <div class="text-[11px] text-mute">Stored in this assistant's commands file. Pinned ones show as chips.</div>
      </div>
      <button class="ml-auto flex items-center gap-1 rounded-md px-2 py-1 text-[12px] text-accent hover:bg-accent-soft" onclick={add}><Plus size={13} /> Add</button>
    </div>
    <div class="space-y-2">
      {#each draft as c, i (i)}
        <div class="space-y-1.5 rounded-lg border bg-raised p-2.5 {isBlank(c) ? 'border-accent/50 ring-2 ring-accent/15' : 'border-line'}">
          <div class="flex items-center gap-1.5">
            <button
              class="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent hover:ring-1 hover:ring-accent/40 {picking === i ? 'ring-1 ring-accent/60' : ''}"
              onclick={() => (picking = picking === i ? null : i)}
              title="Change icon"
              aria-label="Change icon"
              aria-expanded={picking === i}
            ><Icon name={c.icon} /></button>
            <span class="text-mute">/</span>
            <input id="cmd-name-{i}" class="{field} min-w-0 font-mono {NAME_RE.test(c.name) || isBlank(c) ? '' : 'border-danger/60'}" bind:value={c.name} placeholder="name, e.g. checkin" aria-label="Name" autocapitalize="off" autocomplete="off" spellcheck="false" />
            <button class="rounded p-1 {c.pinned ? 'text-accent' : 'text-mute/60'}" title="Pin as chip" onclick={() => (c.pinned = !c.pinned)}><Pin size={13} /></button>
            <button class="rounded p-1 {c.confirm ? 'text-busy' : 'text-mute/60'}" title="Ask to confirm" onclick={() => (c.confirm = !c.confirm)}><ShieldAlert size={13} /></button>
            <button class="rounded p-1 text-mute hover:text-ink" onclick={() => move(i, -1)} aria-label="Up"><ArrowUp size={13} /></button>
            <button class="rounded p-1 text-mute hover:text-ink" onclick={() => move(i, 1)} aria-label="Down"><ArrowDown size={13} /></button>
            <button class="rounded p-1 text-mute hover:text-danger" onclick={() => remove(i)} aria-label="Delete"><Trash2 size={13} /></button>
          </div>
          {#if picking === i}
            <div class="rounded-md border border-line bg-panel p-1.5">
              <div class="grid grid-cols-8 gap-1">
                {#each ICON_NAMES as n (n)}
                  <button
                    class="flex aspect-square items-center justify-center rounded-md {c.icon === n ? 'bg-accent text-panel' : 'text-mute hover:bg-accent-soft hover:text-accent'}"
                    title={n}
                    aria-label={n}
                    aria-pressed={c.icon === n}
                    onclick={() => {
                      c.icon = n;
                      picking = null;
                    }}
                  ><Icon name={n} size={16} /></button>
                {/each}
              </div>
              <input class="{field} mt-1.5" maxlength="2" placeholder="or an emoji" value={ICON_NAMES.includes(c.icon) ? '' : c.icon} oninput={(e) => (c.icon = e.currentTarget.value || 'zap')} aria-label="Emoji icon" />
            </div>
          {/if}
          <input class={field} bind:value={c.description} placeholder="Label, e.g. Morning check-in" />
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
  {#key host.name}<RemoveHost {host} />{/key}
</div>
<div class="safe-bottom flex items-center gap-2 border-t border-line px-4 pt-2">
  {#if !valid}<span class="text-[11px] text-danger">Names: unique, a-z 0-9 _ -</span>{/if}
  <button class="ml-auto rounded-lg px-3 py-1.5 text-[12px] text-mute hover:bg-line/50" onclick={() => (store.settings = false)}>Close</button>
  <button class="rounded-lg bg-accent px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40" disabled={!valid || saving} onclick={save}>Save</button>
</div>
