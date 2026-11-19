// Monitor tab: each host's usage_stats (sent with its system push) against the audit thresholds.

/** Same limits as services/hub/app/audit.py; test_audit.py checks they stay equal. */
export const COMPACTS_PER_DAY = 5;
export const SPAWNS_PER_HOUR = 15;
export const COST_DAY_MIN = 20;
export const TOOLS_P90 = 2;

/** Naive local time `at` from the node's transcript scan (every 10 min). */
export type UsageStats = {
  cost_day: number;
  cost_median: number;
  /** Month so far; spend on usage credits since the weekly limit hit 100% (null: under it). */
  cost_month?: number;
  credits_since?: string | null;
  cost_credits?: number | null;
  compactions_day: number | null;
  spawns_hour: number;
  spawns_hour_max: number;
  tools_per_turn_p90: number;
  turns: number;
  turns_over_6: number;
  at: string;
};

export type Level = 'ok' | 'warn' | 'bad';

/** Cost alerts like the audit: over 2x the 14 day median and at least $20; warn from 1.5x. */
export function costLevel(s: UsageStats): Level {
  if (s.cost_day < COST_DAY_MIN || !s.cost_median) return 'ok';
  if (s.cost_day > 2 * s.cost_median) return 'bad';
  return s.cost_day > 1.5 * s.cost_median ? 'warn' : 'ok';
}

/** Over the limit is bad, at the limit a warning. */
export function countLevel(n: number | null, limit: number): Level {
  if (n == null) return 'ok';
  return n > limit ? 'bad' : n === limit ? 'warn' : 'ok';
}

export const compactLevel = (s: UsageStats) => countLevel(s.compactions_day, COMPACTS_PER_DAY);
export const spawnLevel = (n: number) => countLevel(n, SPAWNS_PER_HOUR);
export const toolsLevel = (s: UsageStats) => (s.tools_per_turn_p90 > TOOLS_P90 ? 'warn' : 'ok');

/** Worst level of a host's row, for its dot. */
export function hostLevel(s: UsageStats): Level {
  const all = [costLevel(s), compactLevel(s), spawnLevel(s.spawns_hour), spawnLevel(s.spawns_hour_max), toolsLevel(s)];
  return all.includes('bad') ? 'bad' : all.includes('warn') ? 'warn' : 'ok';
}

export const TONE: Record<Level, string> = { ok: 'text-ink', warn: 'text-busy', bad: 'text-danger' };

/** Stats older than 30 min mean the node stopped scanning (it rescans every 10). */
export const isOld = (s: UsageStats, now: number) => now - new Date(s.at).getTime() > 30 * 60_000;
