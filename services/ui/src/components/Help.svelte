<script lang="ts">
  import { store } from '../lib/store.svelte';

  const rows = [
    ['⌘/Ctrl + K', 'Command palette: commands, assistants, agents'],
    ['⌘/Ctrl + 1..9', 'Switch assistant'],
    ['⌘/Ctrl + B', 'Hide / show the sidebar'],
    ['⌘/Ctrl + A', 'Show the Inbox thread (outside text fields)'],
    ['⌘/Ctrl + [ / ]', 'Back / forward through the assistants and threads you opened'],
    ['⌘/Ctrl + Shift + I', 'Interrupt the master'],
    ['/', 'Command menu in the composer'],
    ['Enter / Shift+Enter', 'Send / new line'],
    ['↑ / ↓', 'In an empty composer: your earlier messages in this tab, to edit and send again'],
    ['⌘/Ctrl + J', 'Record a voice note: Enter sends, Esc cancels'],
    ['Esc', 'Close panels, clear input, cancel reply'],
    ['?', 'This help'],
  ];
</script>

{#if store.help}
  <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/25 p-4" role="presentation" onclick={() => (store.help = false)}>
    <div class="w-full max-w-sm rounded-2xl border border-line bg-raised p-4 shadow-2xl">
      <h2 class="mb-3 text-[13px] font-semibold">Keyboard shortcuts</h2>
      <dl class="space-y-1.5">
        {#each rows as [k, v] (k)}
          <div class="flex items-center gap-3 text-[12px]">
            <dt class="w-36 shrink-0"><kbd class="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[10.5px]">{k}</kbd></dt>
            <dd class="text-mute">{v}</dd>
          </div>
        {/each}
      </dl>
      <p class="mt-3 text-[11px] text-mute">On a phone: tap the mic to record and again to send, tap ⚡ for commands, long-press a message to reply.</p>
    </div>
  </div>
{/if}
