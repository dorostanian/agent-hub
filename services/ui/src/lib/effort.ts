// Reasoning effort levels (hub-wide) and the host state shown in the UI.

export const LEVELS = ['low', 'medium', 'high', 'xhigh', 'max'] as const;
export type Level = (typeof LEVELS)[number];
export type Effort = { main: Level; agents: Level; saved: boolean };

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
  agents?: { active?: { kind?: string }[]; background?: number };
};

/** Running background work: subagents doing real work (scheduled jobs excluded) and shells. */
export function backgroundCount(h: HostLike): number {
  const agents = (h.agents?.active ?? []).filter((a) => a.kind !== 'scheduled').length;
  return agents + (h.agents?.background ?? 0);
}

/** What the host is doing: the master state, but "working" while it sits idle and
 * subagents or background shells are still running. */
export function hostState(h: HostLike): string {
  if (!h.online) return 'offline';
  if (h.master_state === 'idle' && backgroundCount(h) > 0) return 'working';
  return h.master_state;
}
