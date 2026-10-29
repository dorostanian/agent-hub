<script lang="ts">
  import { AudioLines, Check, CircleAlert } from '@lucide/svelte';
  import { api } from '../lib/api';
  import type { TtsSettings } from '../lib/readaloud';
  import { toast } from '../lib/store.svelte';

  // hub-wide Gemini voice for "Read aloud" and the assistants' spoken replies (hub-notify --voice)
  let tts = $state<TtsSettings | null>(null);
  let busy = $state<string | null>(null);
  $effect(() => {
    api.tts().then((t) => (tts = t)).catch((e) => toast(String(e)));
  });

  async function pick(voice: string) {
    if (!tts || tts.voice === voice) return;
    busy = voice;
    try {
      tts = await api.putTts(voice);
    } catch (e) {
      toast(String(e));
    }
    busy = null;
  }
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">Voice</div>
    <div class="text-[11px] text-mute">Read aloud and spoken replies (<code class="text-[10.5px]">hub-notify --voice</code>), hub-wide.</div>
  </div>
  {#if tts}
    <div class="mb-2 flex items-center gap-1.5 rounded-lg border border-line bg-raised px-2.5 py-1.5 text-[11.5px]">
      {#if tts.configured}
        <AudioLines size={13} class="shrink-0 text-idle" />
        <span class="truncate">Gemini <span class="font-mono text-[10.5px] text-mute">{tts.model}</span></span>
      {:else}
        <CircleAlert size={13} class="shrink-0 text-busy" />
        <span class="text-mute">No <code class="text-[10.5px]">GEMINI_API_KEY</code>: the browser voice reads, the node's own TTS speaks.</span>
      {/if}
    </div>
    <div class="grid grid-cols-3 gap-1 sm:grid-cols-4" role="radiogroup" aria-label="Voice">
      {#each tts.voices as v (v.name)}
        {@const on = tts.voice === v.name}
        <button
          role="radio"
          aria-checked={on}
          disabled={busy !== null}
          class="relative flex min-w-0 flex-col items-start rounded-md border px-2 py-1 text-left transition-colors disabled:opacity-60
            {on ? 'border-accent/50 bg-accent-soft' : 'border-line bg-raised hover:bg-line/40'}"
          onclick={() => pick(v.name)}
        >
          <span class="w-full truncate text-[11.5px] {on ? 'font-semibold text-accent' : ''} {busy === v.name ? 'animate-pulse' : ''}">{v.name}</span>
          <span class="w-full truncate text-[10px] text-mute">{v.style}</span>
          {#if on}<Check size={11} class="absolute top-1 right-1 text-accent" />{/if}
        </button>
      {/each}
    </div>
  {:else}
    <div class="h-16 animate-pulse rounded-lg bg-line/40"></div>
  {/if}
</div>
