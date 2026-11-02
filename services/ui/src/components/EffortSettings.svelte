<script lang="ts">
  import { Bot, MessageSquare } from '@lucide/svelte';
  import { CODEX_MODELS, DEFAULT_CODEX_MODELS, LEVELS, LEVEL_HINT, levelTone, type CodexModel, type Level } from '../lib/effort';
  import { setEffort, store } from '../lib/store.svelte';
  import EffortIcon from './EffortIcon.svelte';

  let busy = $state<string | null>(null);
  const codexOn = $derived(store.hosts.some((h) => h.capabilities?.agent === 'codex'));
  const rows = [
    { key: 'main', label: 'Main assistant', hint: 'Answers and routes. Keep it fast.', icon: MessageSquare },
    { key: 'agents', label: 'Subagents', hint: 'The background agents doing the real work.', icon: Bot },
  ] as const;

  async function pickModel(key: 'main' | 'agents', model: CodexModel) {
    busy = `${key}:model`;
    await setEffort({ codex: { ...(store.effort.codex ?? DEFAULT_CODEX_MODELS), [key]: model } });
    busy = null;
  }

  async function pick(key: 'main' | 'agents', level: Level) {
    if (store.effort[key] === level && store.effort.saved) return;
    busy = `${key}:${level}`;
    await setEffort({ [key]: level });
    busy = null;
  }
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">{#if codexOn}Models &amp; reasoning effort{:else}Reasoning effort{/if}</div>
    <div class="text-[11px] text-mute">
      {#if codexOn}
        Effort is hub-wide. Model choices apply to Codex. Saving restarts Codex on the same conversation; current work stops.
      {:else}
        Hub-wide, for every assistant. A change goes to each node right away (offline ones on reconnect).
      {/if}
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
        {#if codexOn}
          <label class="mb-2 flex items-center gap-2 text-[11px] text-mute">
            Codex model
            <select aria-label="{r.label} Codex model" disabled={busy !== null}
              class="min-w-0 flex-1 rounded-md border border-line bg-panel px-2 py-1.5 text-[12px] text-ink"
              value={(store.effort.codex ?? DEFAULT_CODEX_MODELS)[r.key]}
              onchange={(e) => pickModel(r.key, e.currentTarget.value as CodexModel)}>
              {#each CODEX_MODELS as model}
                <option value={model.id}>{model.label}</option>
              {/each}
            </select>
          </label>
        {/if}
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
