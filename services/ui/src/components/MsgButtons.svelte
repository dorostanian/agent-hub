<script lang="ts">
  import { Check } from '@lucide/svelte';
  import { answerText } from '../lib/receipts';
  import { answer } from '../lib/store.svelte';
  import type { Msg } from '../lib/types';

  // a message's inline buttons, or its answer once chosen: the chat bubble and the bell card
  let { m }: { m: Msg } = $props();
  const chosen = $derived(m.answer?.value);
</script>

{#if m.answer && m.answer.type !== 'form' && (m.buttons?.length || m.select)}
  <div class="mt-1.5 flex items-start gap-1 text-[12px] text-accent" data-answer>
    <Check size={13} strokeWidth={2.25} class="mt-px shrink-0" />
    <span class="min-w-0 break-words">{answerText(m.answer)}</span>
  </div>
{:else if m.buttons?.length}
  <div class="mt-2 space-y-1">
    {#each m.buttons as row, r (r)}
      <div class="flex gap-1">
        {#each row as b (b)}
          <button
            class="flex-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-medium transition-colors
              {chosen === b ? 'border-accent bg-accent text-panel' : 'border-line bg-panel/60 hover:border-accent/60'}
              disabled:cursor-default {m.answer && chosen !== b ? 'opacity-45' : ''}"
            disabled={!!m.answer}
            onclick={() => answer(m, 'button', b)}
          >{b}</button>
        {/each}
      </div>
    {/each}
  </div>
{/if}
