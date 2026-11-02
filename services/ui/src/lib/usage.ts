// Plan usage of each assistant (5-hour and weekly windows), saved by the node's status line
// wrapper and sent with its system stats.

/** Times in epoch seconds: `resets_at`, and `at` when the status line last saw the windows. */
export type UsageWindow = { used_percentage: number; resets_at: number };
export type PlanUsage = { five_hour?: UsageWindow | null; seven_day?: UsageWindow | null; at: number };

export type UsageRow = { key: '5h' | 'week'; name: string; used: number; left: number; resets: string; resets_at: number };

export const USAGE_STALE_MS = 15 * 60_000;

export const usageStale = (u: PlanUsage, now: number) => now - u.at * 1000 > USAGE_STALE_MS;

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const two = (n: number) => String(n).padStart(2, '0');

/** Local reset time: "18:00" today, else "Tue 09:00". */
export function resetLabel(epoch: number, now: number): string {
  const d = new Date(epoch * 1000);
  const time = `${two(d.getHours())}:${two(d.getMinutes())}`;
  return d.toDateString() === new Date(now).toDateString() ? time : `${DAYS[d.getDay()]} ${time}`;
}

/** The windows still running (a passed reset makes its numbers wrong), 5-hour first. */
export function usageRows(u: PlanUsage | null | undefined, now: number): UsageRow[] {
  const wins = [['5h', '5-hour', u?.five_hour], ['week', 'Weekly', u?.seven_day]] as const;
  return wins.flatMap(([key, name, w]) =>
    w && w.resets_at * 1000 > now
      ? [{ key, name, used: w.used_percentage, left: Math.max(0, Math.round(100 - w.used_percentage)), resets: resetLabel(w.resets_at, now), resets_at: w.resets_at }]
      : [],
  );
}

/** The window closest to its limit: least left, the later reset on a tie (it blocks longer). */
export const bottleneck = (rows: UsageRow[]): UsageRow | undefined =>
  [...rows].sort((a, b) => a.left - b.left || b.resets_at - a.resets_at)[0];

/** Warning color by % left: amber at 20 or less, red at 5 or less, else muted; faded when stale. */
export function usageTone(left: number, stale: boolean): string {
  if (stale) return 'text-mute/60';
  return left <= 5 ? 'text-danger' : left <= 20 ? 'text-busy' : 'text-mute';
}

/** Status card line: "5h 62% left, resets 18:00 · week 80% left, resets Tue 09:00". */
export const usageLine = (rows: UsageRow[]) => rows.map((r) => `${r.key} ${r.left}% left, resets ${r.resets}`).join(' · ');

export function usageTitle(u: PlanUsage, rows: UsageRow[], now: number): string {
  const seen = resetLabel(u.at, now);
  return [
    'Plan usage',
    ...rows.map((r) => `${r.name}: ${r.left}% left, resets ${r.resets}`),
    usageStale(u, now) ? `stale, last seen ${seen}` : `seen ${seen}`,
  ].join('\n');
}

/** Which subscription runs the assistant: A, or B (the backup) after A hit its usage limit;
 * `a_resets` (epoch seconds) once A's reset time is known. */
export type Account = { active: 'A' | 'B'; a_resets: number | null };

export function accountTitle(a: Account, now: number): string {
  if (a.active === 'A') return 'Account A in use (backup account B ready)';
  const back = a.a_resets && a.a_resets * 1000 > now ? `, back to A at ${resetLabel(a.a_resets, now)}` : '';
  return `Backup account B in use: A hit its usage limit${back}`;
}
