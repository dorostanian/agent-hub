// CPU and memory of each assistant's machine, as sent by its node every ~30 s.

export type SystemStats = {
  cpu: number;
  mem: number;
  load: number[];
  cores: number;
  mem_used_gb: number;
  mem_total_gb: number;
  at: string;
};

export const STALE_MS = 2 * 60_000;

export const isStale = (s: SystemStats, now: number) => now - new Date(s.at).getTime() > STALE_MS;

/** Text color for a percentage: soft green < 70, amber < 90, red from 90; grey when stale. */
export function tone(pct: number, stale: boolean): string {
  if (stale) return 'text-mute/60';
  return pct < 70 ? 'text-idle' : pct < 90 ? 'text-busy' : 'text-danger';
}

export function systemTitle(s: SystemStats, now: number): string {
  const load = s.load.length ? `load ${s.load.map((x) => x.toFixed(2)).join(' ')}` : '';
  const cores = s.cores ? ` (${s.cores} cores)` : '';
  const ago = Math.round((now - new Date(s.at).getTime()) / 1000);
  const when = isStale(s, now) ? `stale, last ${Math.round(ago / 60)} min ago` : `${Math.max(ago, 0)} s ago`;
  return [
    `CPU ${Math.round(s.cpu)}%${load ? `, ${load}` : ''}${cores}`,
    `Memory ${Math.round(s.mem)}%: ${s.mem_used_gb} of ${s.mem_total_gb} GB`,
    when,
  ].join('\n');
}
