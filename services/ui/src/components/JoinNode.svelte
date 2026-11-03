<script lang="ts">
  import { Check, Copy, ServerCog, X } from '@lucide/svelte';
  import { guessOs, installCommand, JOIN_OS, joinGuide, nodeName, type JoinOs } from '../lib/joinguide';
  import { copy } from '../lib/util';

  // Join this hub from a new machine: the install one-liner, or the written steps for a coding agent.
  let { onclose }: { onclose: () => void } = $props();

  let os = $state<JoinOs>(guessOs(navigator.platform || ''));
  let mode = $state<'script' | 'steps'>('script');
  let name = $state('');
  let copied = $state(false);
  let box: HTMLTextAreaElement | undefined = $state();
  const text = $derived(mode === 'script' ? installCommand(location.origin, os, name) : joinGuide(location.origin, os));
  const tab = (on: boolean) => `rounded-md px-2 py-0.5 transition-colors ${on ? 'bg-accent-soft text-ink' : 'text-mute hover:text-ink'}`;

  async function copyText() {
    if (await copy(text)) {
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } else {
      // clipboard needs https or localhost: select it for Cmd/Ctrl+C instead
      box?.focus();
      box?.select();
    }
  }

  // capture phase, so Escape closes only this panel and not Settings behind it
  function onKey(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();
    onclose();
  }
</script>

<svelte:window onkeydowncapture={onKey} />

<div
  class="fixed inset-0 z-50 flex items-center justify-center bg-black/25 p-4"
  role="presentation"
  onclick={(e) => e.target === e.currentTarget && onclose()}
>
  <div class="flex max-h-[85vh] w-full max-w-lg flex-col rounded-2xl border border-line bg-raised p-4 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="join-title">
    <div class="mb-1 flex items-center gap-2">
      <h2 id="join-title" class="flex items-center gap-1.5 text-[13px] font-semibold">
        <ServerCog size={14} class="text-accent" /> Add an assistant node
      </h2>
      <button class="ml-auto rounded-md p-1 text-mute hover:bg-line/50 hover:text-ink" aria-label="Close" onclick={onclose}><X size={14} /></button>
    </div>
    <p class="mb-2.5 text-[11px] text-mute">
      {mode === 'script'
        ? 'Run this on the new machine. It says what it will do, checks git, tmux, python3, curl and uv, then installs the node.'
        : 'Paste this into the coding agent on the new machine. It also sets up the assistant.'}
      No token to paste: the node makes its own, and you approve "New assistant node" here.
    </p>
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <div class="flex rounded-lg border border-line p-0.5 text-[11px]" role="group" aria-label="Operating system">
        {#each JOIN_OS as o (o.id)}
          <button class={tab(os === o.id)} aria-pressed={os === o.id} onclick={() => (os = o.id)}>{o.label}</button>
        {/each}
      </div>
      <div class="flex rounded-lg border border-line p-0.5 text-[11px]" role="group" aria-label="Format">
        <button class={tab(mode === 'script')} aria-pressed={mode === 'script'} onclick={() => (mode = 'script')}>Script</button>
        <button class={tab(mode === 'steps')} aria-pressed={mode === 'steps'} onclick={() => (mode = 'steps')}>Steps</button>
      </div>
      <button class="ml-auto flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1 text-[11.5px] hover:bg-line/40" onclick={copyText}>
        {#if copied}<Check size={12} class="text-idle" /> Copied{:else}<Copy size={12} /> Copy{/if}
      </button>
    </div>
    {#if mode === 'script'}
      <input
        value={name}
        oninput={(e) => (name = e.currentTarget.value = nodeName(e.currentTarget.value))}
        placeholder="Node name (optional, else the script asks)"
        aria-label="Node name"
        class="mb-2 w-full rounded-lg border border-line bg-panel/60 px-2.5 py-1 text-[11.5px] outline-none focus:border-accent"
      />
    {/if}
    <textarea
      bind:this={box}
      readonly
      aria-label={mode === 'script' ? 'Install command' : 'Setup instructions'}
      class="scroll-thin w-full flex-1 resize-none rounded-lg border border-line bg-panel/60 p-2.5 font-mono text-[10.5px] leading-relaxed text-ink outline-none focus:border-accent {mode === 'script' ? (os === 'windows' ? 'min-h-[13rem]' : 'min-h-[3.5rem]') : 'min-h-[40vh]'}"
      value={text}
    ></textarea>
    {#if mode === 'script'}
      <p class="mt-2 text-[10.5px] text-mute">
        {os === 'windows' ? 'PowerShell. Native Windows is not supported, so the node runs in WSL 2. ' : ''}{os === 'mac' ? 'Installs a launchd job.' : 'Installs a systemd user service.'}
        Assistant setup (rules, session, jobs) is in Steps.
      </p>
    {/if}
  </div>
</div>
