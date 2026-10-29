import type { Agent } from './types';

export type RunGroup = { key: string; label: string; count: number; last_at: string | null; latest: Agent };

const NOISE = /\[scheduled\]|\b(hourly|daily|nightly|weekly|scheduled)\b/gi;
const time = (iso: string | null) => (iso ? new Date(iso).getTime() : 0);

/** Description without schedule words, for grouping repeated runs ("Hourly mail-watch" = "Mail-watch"). */
export function runLabel(description: string): string {
  const s = description.replace(NOISE, ' ').replace(/\s+/g, ' ').trim();
  return s ? s[0].toUpperCase() + s.slice(1) : description.trim();
}

/** Group agents by normalized description, newest group first. */
export function groupRuns(agents: Agent[]): RunGroup[] {
  const groups = new Map<string, RunGroup>();
  for (const a of agents) {
    const label = runLabel(a.description || a.id);
    const key = label.toLowerCase();
    const g = groups.get(key);
    if (!g) groups.set(key, { key, label, count: 1, last_at: a.last_at, latest: a });
    else {
      g.count += 1;
      if (time(a.last_at) > time(g.last_at)) Object.assign(g, { last_at: a.last_at, latest: a });
    }
  }
  return [...groups.values()].sort((x, y) => time(y.last_at) - time(x.last_at));
}

/** Finished work split into a few recent chips (grouped) and the rest for the dropdown. */
export function splitFinished(finished: Agent[], now: number, max = 3, windowMs = 2 * 3600_000) {
  const work = finished.filter((a) => a.kind !== 'scheduled');
  const groups = groupRuns(work);
  const recent = groups.filter((g) => now - time(g.last_at) < windowMs).slice(0, max);
  const rest = groups.filter((g) => !recent.includes(g));
  return { recent, rest, restCount: rest.reduce((n, g) => n + g.count, 0) };
}
