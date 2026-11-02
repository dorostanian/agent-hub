// Reasoning effort levels (per assistant) and the host state shown in the UI.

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
  { id: 'claude-opus-5-5', label: 'Opus 5.5 · deep work' },
  { id: 'claude-fable-5-1', label: 'Fable 5.1' },
] as const;
export type ClaudeModel = (typeof CLAUDE_MODELS)[number]['id'];
export const DEFAULT_CLAUDE_MODELS: { main: ClaudeModel; agents: ClaudeModel } = {
  main: 'default', agents: 'default',
};
// GitHub Copilot CLI models per role (its ids use dots); `auto` lets Copilot pick per request
export const COPILOT_MODELS = [
  { id: 'auto', label: 'Auto · Copilot picks' },
  { id: 'claude-haiku-5.5', label: 'Claude Haiku 5.5 · fast' },
  { id: 'claude-sonnet-5.5', label: 'Claude Sonnet 5.5 · balanced' },
  { id: 'claude-opus-5.5', label: 'Claude Opus 5.5 · deep work' },
  { id: 'gpt-6-luna', label: 'GPT-6 Luna · fast' },
  { id: 'gpt-6.1-sol', label: 'GPT-6.1 Sol · capable worker' },
  { id: 'gpt-6-astra', label: 'GPT-6 Astra · demanding work' },
] as const;
export type CopilotModel = (typeof COPILOT_MODELS)[number]['id'];
export const DEFAULT_COPILOT_MODELS: { main: CopilotModel; agents: CopilotModel } = {
  main: 'claude-sonnet-5.5', agents: 'claude-opus-5.5',
};
export type Effort = {
  main: Level;
  agents: Level;
  saved: boolean;
  codex?: { main: CodexModel; agents: CodexModel };
  claude?: { main: ClaudeModel; agents: ClaudeModel };
  copilot?: { main: CopilotModel; agents: CopilotModel };
};

export const DEFAULT_EFFORT: Effort = { main: 'low', agents: 'xhigh', saved: false };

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
