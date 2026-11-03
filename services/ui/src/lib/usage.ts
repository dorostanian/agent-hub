// Plan usage of each assistant (5-hour and weekly windows), saved by the node's status line
// wrapper and sent with its system stats.

/** Times in epoch seconds: `resets_at`, and `at` when the status line last saw the windows. */
export type UsageWindow = { used_percentage: number; resets_at: number };
/** Today's share of the weekly quota, all in % of the week: `budget` for the day (weekly % left at the
 * start of today over the days to the reset), `used` since then, `left` of the budget; `start_at` is
 * when the starting reading was taken (epoch seconds); `estimated`: no reading from before today, so
 * the start (and with it used and left) is a guess. */
export type DayQuota = { budget: number; used: number; left: number; start_used: number; start_at: number; estimated?: boolean };
export type PlanUsage = { five_hour?: UsageWindow | null; seven_day?: UsageWindow | null; day?: DayQuota | null; at: number };

export type UsageRow = { key: '5h' | 'week'; name: string; used: number; left: number; resets: string; timeLeft: string; resets_at: number };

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

/** Time to a reset: "3.4d" from a day up (one decimal, "1d", "3d"), "9h" under a day, "42m" under an hour. */
export function timeLeft(epoch: number, now: number): string {
  const ms = Math.max(0, epoch * 1000 - now);
  const mins = Math.round(ms / 60_000);
  if (mins < 60) return `${Math.max(1, mins)}m`;
  const hours = Math.round(ms / 3_600_000);
  return hours < 24 ? `${hours}h` : `${Math.round(ms / 8_640_000) / 10}d`;
}

/** The windows still running (a passed reset makes its numbers wrong), 5-hour first. */
export function usageRows(u: PlanUsage | null | undefined, now: number): UsageRow[] {
  const wins = [['5h', '5-hour', u?.five_hour], ['week', 'Weekly', u?.seven_day]] as const;
  return wins.flatMap(([key, name, w]) =>
    w && w.resets_at * 1000 > now
      ? [{ key, name, used: w.used_percentage, left: Math.max(0, Math.round(100 - w.used_percentage)), resets: resetLabel(w.resets_at, now), timeLeft: timeLeft(w.resets_at, now), resets_at: w.resets_at }]
      : [],
  );
}

export type DayRow = { pct: number; share: string; budget: string; week: number; from: string; estimated: boolean };

/** % of the week: one decimal below 10 ("3.1"), whole above ("12"). */
const weekPct = (n: number) => String(n >= 10 ? Math.round(n) : Math.round(n * 10) / 10);

/** What is left of today's budget while the weekly window runs: % of the day's budget (0 to 100),
 * the share of the week it is, the budget, the weekly % left, where the count started, and whether
 * that start is estimated. */
export function dayRow(u: PlanUsage | null | undefined, now: number): DayRow | null {
  const week = usageRows(u, now).find((r) => r.key === 'week');
  const d = u?.day;
  if (!d || !week) return null;
  const midnight = new Date(now).setHours(0, 0, 0, 0);
  return {
    pct: d.budget > 0 ? Math.min(100, Math.max(0, Math.round((d.left / d.budget) * 100))) : 0,
    share: weekPct(d.left),
    budget: weekPct(d.budget),
    week: week.left,
    from: d.start_at * 1000 < midnight ? 'start of day' : resetLabel(d.start_at, now),
    estimated: !!d.estimated,
  };
}

/** "62%", "~62%" while the start of the day is estimated. */
export const dayPct = (d: DayRow) => `${d.estimated ? '~' : ''}${d.pct}%`;

const dayLeft = (d: DayRow) => `${dayPct(d)} left (≈${d.share}% of week)`;
/** Where the day's count started; an estimate says so until a reading from before midnight exists. */
export const dayFrom = (d: DayRow) => (d.estimated ? `start of day estimated (first reading ${d.from})` : `counted from ${d.from}`);
const dayLines = (d: DayRow) => [`Today: ${dayLeft(d)}`, `Day budget ${d.budget}% of week, ${dayFrom(d)}`];

/** "today 62% left (≈3.1% of week)". */
export const dayLabel = (d: DayRow) => `today ${dayLeft(d)}`;

/** Tooltip of the day chip: today and its budget, then the weekly % left. */
export const dayTitle = (d: DayRow) => [...dayLines(d), `Weekly: ${d.week}% left`].join('\n');

/** The window closest to its limit: least left, the later reset on a tie (it blocks longer). */
export const bottleneck = (rows: UsageRow[]): UsageRow | undefined =>
  [...rows].sort((a, b) => a.left - b.left || b.resets_at - a.resets_at)[0];

/** Warning color by % left: amber at 20 or less, red at 5 or less, else muted; faded when stale. */
export function usageTone(left: number, stale: boolean): string {
  if (stale) return 'text-mute/60';
  return left <= 5 ? 'text-danger' : left <= 20 ? 'text-busy' : 'text-mute';
}

/** Status card line: "5h 62% left, resets 18:00 · week 80% left, resets Tue 09:00 · today 62% left (≈3.1% of week)". */
export const usageLine = (rows: UsageRow[], day?: DayRow | null) =>
  [...rows.map((r) => `${r.key} ${r.left}% left, resets ${r.resets}`), ...(day ? [dayLabel(day)] : [])].join(' · ');

export function usageTitle(u: PlanUsage, rows: UsageRow[], now: number): string {
  const seen = resetLabel(u.at, now);
  const day = dayRow(u, now);
  return [
    'Plan usage',
    ...rows.map((r) => `${r.name}: ${r.left}% left, resets ${r.resets}`),
    ...(day ? dayLines(day) : []),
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
