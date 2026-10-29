<script lang="ts">
  import { Bot, MessageSquare } from '@lucide/svelte';
  import { LEVELS, LEVEL_HINT, levelTone, type Level } from '../lib/effort';
  import { setEffort, store } from '../lib/store.svelte';
  import EffortIcon from './EffortIcon.svelte';

  let busy = $state<string | null>(null);
  const rows = [
    { key: 'main', label: 'Main assistant', hint: 'Answers and routes. Keep it fast.', icon: MessageSquare },
    { key: 'agents', label: 'Subagents', hint: 'The background agents doing the real work.', icon: Bot },
  ] as const;

  async function pick(key: 'main' | 'agents', level: Level) {
    if (store.effort[key] === level && store.effort.saved) return;
    busy = `${key}:${level}`;
    await setEffort({ [key]: level });
    busy = null;
  }
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">Reasoning effort</div>
    <div class="text-[11px] text-mute">
      Hub-wide, for every assistant. A change goes to each node right away (offline ones on reconnect).
      {#if !store.effort.saved}<span class="text-busy">Defaults, not sent yet.</span>{/if}
    </div>
  </div>
  <div class="space-y-2">
    {#each rows as r (r.key)}
      {@const cur = store.effort[r.key]}
      <div class="rounded-lg border border-line bg-raised p-2.5">
        <div class="mb-1.5 flex items-center gap-1.5 text-[12px]">
          <r.icon size={13} class="text-accent" />
          <span class="font-medium">{r.label}</span>
          <span class="truncate text-[11px] text-mute">· {r.hint}</span>
        </div>
        <div class="grid grid-cols-5 gap-1" role="radiogroup" aria-label="{r.label} effort">
          {#each LEVELS as l (l)}
            <button
              role="radio"
              aria-checked={cur === l}
              title={LEVEL_HINT[l]}
              disabled={busy !== null}
              class="flex flex-col items-center gap-0.5 rounded-md border px-1 py-1.5 text-[10.5px] transition-colors disabled:opacity-60
                {cur === l ? `border-accent/50 bg-accent-soft ${levelTone(l)}` : 'border-transparent text-mute hover:bg-line/40'}"
              onclick={() => pick(r.key, l)}
            >
              <EffortIcon level={l} size={13} class={busy === `${r.key}:${l}` ? 'animate-pulse' : ''} />
              <span class={cur === l ? 'font-semibold' : ''}>{l}</span>
            </button>
          {/each}
        </div>
      </div>
    {/each}
  </div>
</div>
