// CPU, memory and battery of each assistant's machine, as sent by its node every ~30 s.

import type { UsageStats } from './monitor.ts';
import type { Account, PlanUsage } from './usage.ts';

/** Laptops only; `secs_left` only while on battery and known. */
export type Battery = { percent: number; plugged: boolean; secs_left: number | null };

export type SystemStats = {
  cpu: number;
  mem: number;
  load: number[];
  cores: number;
  mem_used_gb: number;
  mem_total_gb: number;
  battery?: Battery | null;
  /** plan usage from the status line wrapper; null without it */
  usage?: PlanUsage | null;
  /** which subscription runs the assistant; only sent once a backup account is set up */
  account?: Account | null;
  /** cost, compactions, spawns and tool calls; Claude nodes only */
  usage_stats?: UsageStats | null;
  at: string;
};

export const STALE_MS = 2 * 60_000;

export const isStale = (s: SystemStats, now: number) => now - new Date(s.at).getTime() > STALE_MS;

/** Text color for a percentage: soft green < 70, amber < 90, red from 90; grey when stale. */
export function tone(pct: number, stale: boolean): string {
  if (stale) return 'text-mute/60';
  return pct < 70 ? 'text-idle' : pct < 90 ? 'text-busy' : 'text-danger';
}

/** Battery color: red at 15 % or less and amber at 30 % or less while unplugged, else green. */
export function batteryTone(b: Battery, stale: boolean): string {
  if (stale) return 'text-mute/60';
  if (!b.plugged && b.percent <= 15) return 'text-danger';
  if (!b.plugged && b.percent <= 30) return 'text-busy';
  return 'text-idle';
}

function batteryLine(b: Battery): string {
  const left = b.secs_left != null ? `, ${Math.floor(b.secs_left / 3600)}h ${String(Math.floor((b.secs_left % 3600) / 60)).padStart(2, '0')}m left` : '';
  return `Battery ${b.percent}% ${b.plugged ? 'plugged in' : 'on battery'}${left}`;
}

export function systemTitle(s: SystemStats, now: number): string {
  const load = s.load.length ? `load ${s.load.map((x) => x.toFixed(2)).join(' ')}` : '';
  const cores = s.cores ? ` (${s.cores} cores)` : '';
  const ago = Math.round((now - new Date(s.at).getTime()) / 1000);
  const when = isStale(s, now) ? `stale, last ${Math.round(ago / 60)} min ago` : `${Math.max(ago, 0)} s ago`;
  return [
    `CPU ${Math.round(s.cpu)}%${load ? `, ${load}` : ''}${cores}`,
    `Memory ${Math.round(s.mem)}%: ${s.mem_used_gb} of ${s.mem_total_gb} GB`,
    ...(s.battery ? [batteryLine(s.battery)] : []),
    when,
  ].join('\n');
}
