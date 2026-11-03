<script lang="ts">
  import { Check, Copy, ServerCog, X } from '@lucide/svelte';
  import { guessOs, JOIN_OS, joinGuide, type JoinOs } from '../lib/joinguide';
  import { copy } from '../lib/util';

  // Setup text for a coding agent on a new machine: join this hub as a node with an assistant.
  let { onclose }: { onclose: () => void } = $props();

  let os = $state<JoinOs>(guessOs(navigator.platform || ''));
  let copied = $state(false);
  let box: HTMLTextAreaElement | undefined = $state();
  const text = $derived(joinGuide(location.origin, os));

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
    <p class="mb-2.5 text-[11px] text-mute">Paste this into the coding agent on the new machine. It holds no secrets: the node makes its own token and you approve it here.</p>
    <div class="mb-2 flex items-center gap-2">
      <div class="flex rounded-lg border border-line p-0.5 text-[11px]" role="group" aria-label="Operating system">
        {#each JOIN_OS as o (o.id)}
          <button
            class="rounded-md px-2 py-0.5 transition-colors {os === o.id ? 'bg-accent-soft text-ink' : 'text-mute hover:text-ink'}"
            aria-pressed={os === o.id}
            onclick={() => (os = o.id)}
          >{o.label}</button>
        {/each}
      </div>
      <button class="ml-auto flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1 text-[11.5px] hover:bg-line/40" onclick={copyText}>
        {#if copied}<Check size={12} class="text-idle" /> Copied{:else}<Copy size={12} /> Copy{/if}
      </button>
    </div>
    <textarea
      bind:this={box}
      readonly
      aria-label="Setup instructions"
      class="scroll-thin min-h-[40vh] w-full flex-1 resize-none rounded-lg border border-line bg-panel/60 p-2.5 font-mono text-[10.5px] leading-relaxed text-ink outline-none focus:border-accent"
      value={text}
    ></textarea>
  </div>
</div>
