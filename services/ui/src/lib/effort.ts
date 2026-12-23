// Reasoning effort levels (per assistant) and the host state shown in the UI.

import type { AgentHook } from './hostinfo.ts';
import { isOpen, workingOnCount } from './status.ts';

export const LEVELS = ['low', 'medium', 'high', 'xhigh', 'max'] as const;
export type Level = (typeof LEVELS)[number];
export const CODEX_MODELS = [
  { id: 'gpt-6-luna', label: 'GPT-6 Luna · fast coordinator' },
  { id: 'gpt-6.1-sol', label: 'GPT-6.1 Sol · capable worker' },
  { id: 'gpt-6-astra', label: 'GPT-6 Astra · demanding work' },
] as const;
export type CodexModel = (typeof CODEX_MODELS)[number]['id'];
export const DEFAULT_CODEX_MODELS: { main: CodexModel; agents: CodexModel } = {
  main: 'gpt-6-luna', agents: 'gpt-6.1-sol',
};
// Claude models per role; `default` leaves that model as it is (the hub sends nothing for it)
export const CLAUDE_MODELS = [
  { id: 'default', label: 'Default · leave as is' },
  { id: 'claude-haiku-5-5', label: 'Haiku 5.5 · fast' },
  { id: 'claude-sonnet-5-5', label: 'Sonnet 5.5 · balanced' },
  { id: 'claude-opus-5-6', label: 'Opus 5.6 · deep work' },
  { id: 'claude-opus-5-5', label: 'Opus 5.5 · deep work' },
  { id: 'claude-fable-5-2', label: 'Fable 5.2' },
  { id: 'claude-fable-5-1', label: 'Fable 5.1' },
] as const;
export type ClaudeModel = (typeof CLAUDE_MODELS)[number]['id'];
export const DEFAULT_CLAUDE_MODELS: { main: ClaudeModel; agents: ClaudeModel } = {
  main: 'default', agents: 'default',
};
// GitHub Copilot CLI models per role (its ids use dots)
export const COPILOT_MODELS = [
  { id: 'gpt-6.1-sol', label: 'GPT-6.1 Sol · capable worker' },
  { id: 'gpt-6-sol', label: 'GPT-6 Sol' },
  { id: 'gpt-6-luna', label: 'GPT-6 Luna · fast' },
  { id: 'gpt-6-astra', label: 'GPT-6 Astra · demanding work' },
  { id: 'gpt-5.6-sol', label: 'GPT-5.6 Sol' },
  { id: 'gpt-5.6-terra', label: 'GPT-5.6 Terra' },
  { id: 'gpt-5.6-luna', label: 'GPT-5.6 Luna' },
  { id: 'gpt-5.5', label: 'GPT-5.5' },
  { id: 'gpt-5.4', label: 'GPT-5.4' },
  { id: 'gpt-5.4-mini', label: 'GPT-5.4 Mini' },
  { id: 'gpt-5.3-codex', label: 'GPT-5.3 Codex' },
  { id: 'gpt-5-mini', label: 'GPT-5 Mini' },
  { id: 'claude-sonnet-5.5', label: 'Claude Sonnet 5.5 · balanced' },
  { id: 'claude-sonnet-5', label: 'Claude Sonnet 5' },
  { id: 'claude-fable-5.2', label: 'Claude Fable 5.2' },
  { id: 'claude-fable-5.1', label: 'Claude Fable 5.1' },
  { id: 'claude-fable-5', label: 'Claude Fable 5' },
  { id: 'claude-opus-5.6', label: 'Claude Opus 5.6 · deep work' },
  { id: 'claude-opus-5.5', label: 'Claude Opus 5.5 · deep work' },
  { id: 'claude-opus-5', label: 'Claude Opus 5' },
  { id: 'claude-opus-4.8', label: 'Claude Opus 4.8' },
  { id: 'claude-opus-4.8-fast', label: 'Claude Opus 4.8 Fast' },
  { id: 'claude-sonnet-4.6', label: 'Claude Sonnet 4.6' },
  { id: 'claude-haiku-5.5', label: 'Claude Haiku 5.5 · fast' },
  { id: 'claude-haiku-4.5', label: 'Claude Haiku 4.5' },
  { id: 'mai-code-1.1-flash', label: 'MAI Code 1.1 Flash' },
  { id: 'gemini-4-argon', label: 'Gemini 4 Argon' },
  { id: 'gemini-3.8-flash', label: 'Gemini 3.8 Flash' },
  { id: 'gemini-3.7-flash', label: 'Gemini 3.7 Flash' },
  { id: 'grok-4.7', label: 'Grok 4.7' },
  { id: 'grok-4.6', label: 'Grok 4.6' },
  { id: 'grok-4.5', label: 'Grok 4.5' },
  { id: 'kimi-k3', label: 'Kimi K3' },
] as const;
export type CopilotModel = (typeof COPILOT_MODELS)[number]['id'];
export const DEFAULT_COPILOT_MODELS: { main: CopilotModel; agents: CopilotModel } = {
  main: 'claude-sonnet-5.5', agents: 'claude-opus-5.5',
};
export type Effort = {
  main: Level;
  agents: Level;
  max_agents?: number;
  saved: boolean;
  codex?: { main: CodexModel; agents: CodexModel };
  claude?: { main: ClaudeModel; agents: ClaudeModel };
  copilot?: { main: CopilotModel; agents: CopilotModel };
};

/** Why the subagent hook does not enforce the saved Subagents setting, or null when it does
 * (or the host does not report it, or nothing is saved yet). */
export function hookProblem(hook: AgentHook | null | undefined, effort: Effort): string | null {
  if (!hook || !effort.saved) return null;
  if (!hook.installed) return 'not in the CLI settings';
  if (hook.session_env === false) return 'ASSISTANT_DIR not set in the session';
  const id = effort.claude?.agents ?? 'default';
  const model = id === 'default' ? null : id.split('-')[1];
  if (hook.effort !== effort.agents || hook.model !== model) return 'settings file out of date';
  return null;
}

export const DEFAULT_EFFORT: Effort = { main: 'low', agents: 'xhigh', max_agents: 6, saved: false };

export const LEVEL_HINT: Record<Level, string> = {
  low: 'fastest, light reasoning',
  medium: 'balanced',
  high: 'thorough',
  xhigh: 'deep reasoning',
  max: 'deepest, slowest',
};

/** Filled bars in the level icon (1..5). */
export const bars = (level: string | null | undefined) =>
  Math.max(0, LEVELS.indexOf(level as Level)) + 1;

/** Soft text color per level: calm for low, warmer as it gets heavier. */
export const levelTone = (level: string | null | undefined) =>
  ({ low: 'text-idle', medium: 'text-accent', high: 'text-busy', xhigh: 'text-compact', max: 'text-danger' })[
    level as Level
  ] ?? 'text-mute';

export const isLevel = (v: unknown): v is Level => LEVELS.includes(v as Level);

/** Short model name for a chip: `claude-opus-5-5` -> `opus`; others lose `claude-`, a date and `[1m]`. */
export function shortModel(model: string | null | undefined): string {
  if (!model) return '';
  const family = /opus|sonnet|haiku|fable/.exec(model.toLowerCase());
  if (family) return family[0];
  return model.replace(/^claude-/, '').replace(/\[1m\]$/, '').replace(/-\d{8}$/, '');
}

type HostLike = {
  online: boolean;
  master_state: string;
  activity?: { kind?: string };
  status_html?: string | null;
  status_waiting?: { answer?: string | null; reply?: string | null; dismissed?: boolean }[];
  agents?: { active?: { kind?: string }[]; background?: number; processes?: { running?: boolean }[] };
};

/** Real work running now: a busy master (not on a scheduled job) plus subagents doing work.
 * Scheduled jobs and background processes do not count. */
export function workCount(h: HostLike): number {
  const agents = (h.agents?.active ?? []).filter((a) => a.kind !== 'scheduled').length;
  const master = h.master_state === 'busy' && h.activity?.kind !== 'scheduled' ? 1 : 0;
  return master + agents;
}

/** Background processes (shells): the ones named from the transcript, plus `other` when
 * the CLI footer counts more than that, so the total is never lower than the footer. */
export function processCounts(h: HostLike): { named: number; other: number; total: number } {
  const named = (h.agents?.processes ?? []).filter((p) => p.running).length;
  const other = Math.max(0, (h.agents?.background ?? 0) - named);
  return { named, other, total: named + other };
}

/** What the host is doing: the master state, but "working" while it sits idle and
 * subagents are still doing work (background processes alone keep it idle), and
 * "waiting" while it sits idle with nothing running but its pinned status still lists
 * items under "Working on" (e.g. parked on external CI). */
export function hostState(h: HostLike): string {
  if (!h.online) return 'offline';
  if (h.master_state === 'idle' && workCount(h) > 0) return 'working';
  if (h.master_state === 'idle' && workingOnCount(h.status_html) > 0) return 'waiting';
  return h.master_state;
}

/** Open items in the pinned status under "Waiting on you": not answered, replied to or
 * dismissed, as in the bell and the sidebar line. */
export const needsYouCount = (h: HostLike) => (h.status_waiting ?? []).filter(isOpen).length;
