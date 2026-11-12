<script lang="ts">
  import { Bot, MessageSquare, TriangleAlert } from '@lucide/svelte';
  import { CLAUDE_MODELS, CODEX_MODELS, COPILOT_MODELS, DEFAULT_CLAUDE_MODELS, DEFAULT_CODEX_MODELS, DEFAULT_COPILOT_MODELS, DEFAULT_EFFORT, LEVELS, hookProblem, LEVEL_HINT, levelTone, type ClaudeModel, type CodexModel, type CopilotModel, type Level } from '../lib/effort';
  import { setEffort } from '../lib/store.svelte';
  import type { Host } from '../lib/types';
  import EffortIcon from './EffortIcon.svelte';

  let { host }: { host: Host } = $props();
  let busy = $state<string | null>(null);
  const effort = $derived(host.effort ?? DEFAULT_EFFORT);
  const codexOn = $derived(host.capabilities?.agent === 'codex');
  const claudeOn = $derived(host.capabilities?.agent === 'claude');
  const copilotOn = $derived(host.capabilities?.agent === 'copilot');
  const hookIssue = $derived(claudeOn ? hookProblem(host.capabilities?.agent_hook, effort) : null);
  const rows = [
    { key: 'main', label: 'Main assistant', hint: 'Answers and routes. Keep it fast.', icon: MessageSquare },
    { key: 'agents', label: 'Subagents', hint: 'The background agents doing the real work.', icon: Bot },
  ] as const;

  async function pickModel(key: 'main' | 'agents', model: CodexModel) {
    busy = `${key}:model`;
    await setEffort(host.name, { codex: { ...(effort.codex ?? DEFAULT_CODEX_MODELS), [key]: model } });
    busy = null;
  }

  async function pickClaude(key: 'main' | 'agents', model: ClaudeModel) {
    busy = `${key}:model`;
    await setEffort(host.name, { claude: { ...(effort.claude ?? DEFAULT_CLAUDE_MODELS), [key]: model } });
    busy = null;
  }

  async function pickCopilot(key: 'main' | 'agents', model: CopilotModel) {
    busy = `${key}:model`;
    await setEffort(host.name, { copilot: { ...(effort.copilot ?? DEFAULT_COPILOT_MODELS), [key]: model } });
    busy = null;
  }

  async function pick(key: 'main' | 'agents', level: Level) {
    if (effort[key] === level && effort.saved) return;
    busy = `${key}:${level}`;
    await setEffort(host.name, { [key]: level });
    busy = null;
  }
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">{#if codexOn || claudeOn || copilotOn}Models &amp; reasoning effort{:else}Reasoning effort{/if}</div>
    <div class="text-[11px] text-mute">
      {#if codexOn}
        For {host.name} only. Saving restarts Codex on the same conversation; current work stops.
      {:else if copilotOn}
        For {host.name} only. A new main model or main effort restarts Copilot on the same
        conversation (current work stops); subagent changes apply to the next subagent, no restart.
      {:else if claudeOn}
        For {host.name} only, no restart. The main model switches at once (its next reply re-reads
        the chat once); the subagent model applies to the next subagent. Default leaves a model as it is.
      {:else}
        For {host.name} only. A change goes to its node right away (on reconnect when offline).
      {/if}
      {#if !effort.saved}<span class="text-busy">Defaults, not sent yet.</span>{/if}
    </div>
    {#if hookIssue}
      <div class="mt-1.5 flex items-center gap-1.5 rounded-md bg-busy/10 px-2 py-1 text-[11px] text-busy"
        title={hookIssue} data-testid="hook-warning">
        <TriangleAlert size={12} class="shrink-0" />
        <span>hook inactive, restart session</span>
        <span class="truncate text-mute">· {hookIssue}</span>
      </div>
    {/if}
  </div>
  <div class="space-y-2">
    {#each rows as r (r.key)}
      {@const cur = effort[r.key]}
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
              value={(effort.codex ?? DEFAULT_CODEX_MODELS)[r.key]}
              onchange={(e) => pickModel(r.key, e.currentTarget.value as CodexModel)}>
              {#each CODEX_MODELS as model}
                <option value={model.id}>{model.label}</option>
              {/each}
            </select>
          </label>
        {:else if copilotOn}
          <label class="mb-2 flex items-center gap-2 text-[11px] text-mute">
            Copilot model
            <select aria-label="{r.label} Copilot model" disabled={busy !== null}
              class="min-w-0 flex-1 rounded-md border border-line bg-panel px-2 py-1.5 text-[12px] text-ink"
              value={(effort.copilot ?? DEFAULT_COPILOT_MODELS)[r.key]}
              onchange={(e) => pickCopilot(r.key, e.currentTarget.value as CopilotModel)}>
              {#each COPILOT_MODELS as model}
                <option value={model.id}>{model.label}</option>
              {/each}
            </select>
          </label>
        {:else if claudeOn}
          <label class="mb-2 flex items-center gap-2 text-[11px] text-mute">
            Claude model
            <select aria-label="{r.label} Claude model" disabled={busy !== null}
              class="min-w-0 flex-1 rounded-md border border-line bg-panel px-2 py-1.5 text-[12px] text-ink"
              value={(effort.claude ?? DEFAULT_CLAUDE_MODELS)[r.key]}
              onchange={(e) => pickClaude(r.key, e.currentTarget.value as ClaudeModel)}>
              {#each CLAUDE_MODELS as model}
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
