/** When a scheduled job runs: the shapes the hub stores, presets, and a readable summary. */

export type Schedule =
  | { off: true }
  | { every: number; from: string; to: string; days?: number[] }
  | { at: string[]; days?: number[] };

export const MIN_EVERY = 15;
export const MAX_EVERY = 720;
/** Day numbers as launchd has them (0 = Sunday), in the order shown. */
export const WEEK = [1, 2, 3, 4, 5, 6, 0];
export const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
export const WEEKDAYS = [1, 2, 3, 4, 5];
export const WEEKEND = [0, 6];

export const PRESETS = [
  { id: '15', label: '15 min', every: 15 },
  { id: '30', label: '30 min', every: 30 },
  { id: '60', label: 'Hourly', every: 60 },
  { id: '180', label: '3 h', every: 180 },
  { id: 'daily', label: 'Daily', every: 0 },
  { id: 'off', label: 'Off', every: 0 },
  { id: 'custom', label: 'Custom', every: 0 },
] as const;
export type PresetId = (typeof PRESETS)[number]['id'];

const FULL_FROM = '00:00';
const FULL_TO = '23:59';
const CLOCK = /^([01]\d|2[0-3]):([0-5]\d)$/;

export const isClock = (v: string) => CLOCK.test(v);
const mins = (v: string) => Number(v.slice(0, 2)) * 60 + Number(v.slice(3, 5));
const sameDays = (a: number[], b: number[]) => a.length === b.length && b.every((d) => a.includes(d));

/** The preset a schedule belongs to; an interval without a button is `custom`. */
export function presetOf(s: Schedule): PresetId {
  if ('off' in s) return 'off';
  if ('at' in s) return 'daily';
  return PRESETS.find((p) => p.every === s.every)?.id ?? 'custom';
}

/** A fresh schedule for a preset, keeping the days (and the time window of an interval) of `from`. */
export function fromPreset(id: PresetId, prev?: Schedule | null): Schedule {
  const days = prev && !('off' in prev) && prev.days?.length ? { days: prev.days } : {};
  const window = prev && 'every' in prev ? { from: prev.from, to: prev.to } : { from: FULL_FROM, to: FULL_TO };
  if (id === 'off') return { off: true };
  if (id === 'daily') return { at: prev && 'at' in prev ? prev.at : ['08:00'], ...days };
  const every = PRESETS.find((p) => p.id === id)?.every || (prev && 'every' in prev ? prev.every : 90);
  return { every, ...window, ...days };
}

export function daysText(days?: number[]): string {
  if (!days?.length || days.length === 7) return '';
  if (sameDays(days, WEEKDAYS)) return 'weekdays';
  if (sameDays(days, WEEKEND)) return 'weekends';
  return WEEK.filter((d) => days.includes(d)).map((d) => DAY_NAMES[d]).join(', ');
}

/** "every 2 h, 08:00-22:00", "weekdays at 08:00", "every hour at :30", "off". */
export function summary(s: Schedule): string {
  if ('off' in s) return 'off';
  const days = daysText(s.days);
  if ('at' in s) return `${days || 'daily'} at ${[...s.at].sort().join(', ')}`;
  const n = s.every;
  let text = n === 60 ? 'every hour' : n % 60 === 0 ? `every ${n / 60} h` : `every ${n} min`;
  const [from, to] = [s.from || FULL_FROM, s.to || FULL_TO];
  if (n % 60 === 0 && from.startsWith('00:') && from !== FULL_FROM && to === FULL_TO) text += ` at :${from.slice(3)}`;
  else if (from !== FULL_FROM || to !== FULL_TO) text += `, ${from}-${to}`;
  return days ? `${text}, ${days}` : text;
}

/** What is wrong with a schedule, or null when the hub will take it. */
export function problem(s: Schedule): string | null {
  if ('off' in s) return null;
  if ('at' in s) {
    if (!s.at.length) return 'Add a time';
    if (s.at.some((t) => !isClock(t))) return 'Pick a time for each entry';
  } else {
    if (!Number.isInteger(s.every) || s.every < MIN_EVERY || s.every > MAX_EVERY) return `Every ${MIN_EVERY} to ${MAX_EVERY} minutes`;
    if (!isClock(s.from) || !isClock(s.to)) return 'Pick a start and an end time';
    if (mins(s.to) < mins(s.from)) return 'The end must be after the start';
  }
  return s.days && !s.days.length ? 'Pick at least one day' : null;
}

export const sameSchedule = (a: Schedule | null | undefined, b: Schedule | null | undefined) =>
  JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** Normalize like the hub: all seven days = no days, times sorted and unique. */
export function tidy(s: Schedule): Schedule {
  if ('off' in s) return s;
  const days = s.days && s.days.length < 7 ? { days: [...new Set(s.days)].sort((a, b) => a - b) } : {};
  if ('at' in s) return { at: [...new Set(s.at)].sort(), ...days };
  return { every: s.every, from: s.from, to: s.to, ...days };
}

/** The next start of a launchd job from its calendar times ("08:00", "Mon 14:05", "hourly :30"),
 * or null (interval, keep-alive or on-demand jobs: launchd does not say when). */
export function nextRun(times: string[], now = new Date()): Date | null {
  let best: Date | null = null;
  for (const t of times) {
    const m = /^(?:(Sun|Mon|Tue|Wed|Thu|Fri|Sat) )?(?:(\d\d):(\d\d)|hourly :(\d\d))$/.exec(t);
    if (!m) continue;
    const day = m[1] ? DAY_NAMES.indexOf(m[1]) : null;
    const hourly = m[4] != null;
    for (let i = 0; i <= (hourly ? 8 * 24 : 7); i++) {
      const d = new Date(now);
      d.setSeconds(0, 0);
      if (hourly) d.setHours(now.getHours() + i, Number(m[4]));
      else {
        d.setDate(now.getDate() + i);
        d.setHours(Number(m[2]), Number(m[3]));
      }
      if (d <= now || (day != null && d.getDay() !== day)) continue;
      if (!best || d < best) best = d;
      break;
    }
  }
  return best;
}

/** "14:05" today, "Mon 08:00" within a week, else "2026-12-01 08:00". */
export function whenText(d: Date, now = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0');
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return hm;
  if (d.getTime() - now.getTime() < 6 * 86_400_000) return `${DAY_NAMES[d.getDay()]} ${hm}`;
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${hm}`;
}
