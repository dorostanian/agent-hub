// Settings data: per-assistant snapshot (capabilities + info sections the node pushes) and the
// hub-wide peer policy. Pure helpers only, so they run under node --test.

export type Capabilities = {
  agent: 'claude' | 'opencode' | null;
  version: string | null;
  account: boolean;
  mcp: boolean;
  model: boolean;
  compact: boolean;
  schedules: 'launchd' | null;
  rules: boolean;
};

type Stamped = { at?: string };

export type AccountInfo = Stamped & {
  loggedIn?: boolean;
  authMethod?: string;
  apiProvider?: string;
  email?: string;
  orgName?: string;
  subscriptionType?: string;
  needs_login?: boolean;
  error?: string;
  oauth?: Partial<{
    displayName: string;
    organizationName: string;
    billingType: string;
    organizationRateLimitTier: string;
    userRateLimitTier: string;
    seatTier: string;
    hasExtraUsageEnabled: boolean;
  }>;
};
export type UsageLimit = { label: string; pct: number; resets: string | null };
export type UsageInfo = Stamped & { plan?: string; limits?: UsageLimit[]; measured_at?: string; error?: string };
export type Server = { name: string; scope: 'user' | 'local' | 'project'; type: string };
export type ConnectorsInfo = Stamped & {
  cwd?: string;
  servers?: Server[];
  enabled?: string[];
  disabled?: string[];
  enabled_mcpjson?: string[];
  disabled_mcpjson?: string[];
};
export type LiveStatus = 'connected' | 'failed' | 'needs_auth' | 'unknown';
export type McpLiveInfo = Stamped & { servers?: { name: string; status: LiveStatus; label: string }[]; error?: string };
export type HostInfoPart = Stamped & {
  description?: string;
  agent?: string;
  tmux_target?: string;
  cwd?: string | null;
  model?: string | null;
  context_tokens?: number | null;
  compact_at?: number | null;
  effort?: string | null;
};
export type Job = {
  job: string;
  label: string;
  times: string[];
  interval: number | null;
  keep_alive: boolean;
  prompt: string | null;
  runnable: boolean;
  loaded: boolean;
  state?: string | null;
  runs?: number | null;
  last_exit?: string | null;
};
export type SchedulesInfo = Stamped & { jobs?: Job[]; kicked?: { job: string; ok: boolean; at: string } };
export type RulesInfo = Stamped & {
  shared?: { text: string | null; sha: string | null; dirty: boolean | null; ahead: number | null; behind: number | null };
  local?: { exists: boolean; bytes: number };
  /** in hub memory only for a few minutes; null once gone */
  local_text?: string | null;
};
export type HostInfo = Partial<{
  account: AccountInfo;
  usage: UsageInfo;
  connectors: ConnectorsInfo;
  mcp_live: McpLiveInfo;
  host: HostInfoPart;
  schedules: SchedulesInfo;
  rules: RulesInfo;
}>;
export type InfoPart = keyof HostInfo;
export type HostSettings = { host: string; capabilities: Capabilities | null; info: HostInfo };

// tabs

export const HOST_TABS = ['chat', 'host', 'account', 'connectors', 'schedules', 'rules'] as const;
export type HostTab = (typeof HOST_TABS)[number];

/** What a tab refreshes. */
export const TAB_PARTS: Record<Exclude<HostTab, 'chat'>, InfoPart[]> = {
  host: ['host'],
  account: ['account', 'usage'],
  connectors: ['connectors', 'mcp_live'],
  schedules: ['schedules'],
  rules: ['rules'],
};

/** 'ok' shows the tab, 'off' greys it (the host does not report it), 'update' = older node. */
export function tabState(caps: Capabilities | null | undefined, tab: HostTab): 'ok' | 'off' | 'update' {
  if (tab === 'chat') return 'ok';
  if (!caps) return 'update';
  const on = { host: true, account: caps.account, connectors: caps.mcp, schedules: !!caps.schedules, rules: caps.rules }[tab];
  return on ? 'ok' : 'off';
}

/** Merge a pushed batch of sections into what the panel holds. */
export function mergeInfo(info: HostInfo | undefined, parts: HostInfo): HostInfo {
  return { ...(info ?? {}), ...parts };
}

// connectors

export type ConnectorRow = {
  name: string;
  scope: Server['scope'] | 'other';
  type: string | null;
  off: boolean;
  status: LiveStatus | null;
  label: string | null;
};

/** Configured servers plus live status; servers only the live check knows (claude.ai
 * connectors, plugins) are listed as scope "other". */
export function connectorRows(c: ConnectorsInfo | undefined, live: McpLiveInfo | undefined): ConnectorRow[] {
  const off = new Set([...(c?.disabled ?? []), ...(c?.disabled_mcpjson ?? [])]);
  const status = new Map((live?.servers ?? []).map((s) => [s.name, s]));
  const rows: ConnectorRow[] = (c?.servers ?? []).map((s) => {
    const l = status.get(s.name);
    status.delete(s.name);
    return { name: s.name, scope: s.scope, type: s.type, off: off.has(s.name), status: l?.status ?? null, label: l?.label ?? null };
  });
  for (const l of status.values())
    rows.push({ name: l.name, scope: 'other', type: null, off: off.has(l.name), status: l.status, label: l.label });
  return rows;
}

// host

export const fmtTokens = (n: number | null | undefined) =>
  n == null ? '?' : n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);

/** Context use against the compact threshold, 0..100 (null when unknown). */
export function contextPct(h: HostInfoPart | undefined): number | null {
  if (!h?.compact_at || h.context_tokens == null) return null;
  return Math.min(100, Math.round((h.context_tokens / h.compact_at) * 100));
}

/** Soft tone for a usage or context bar. */
export const pctTone = (pct: number) => (pct >= 90 ? 'bg-danger' : pct >= 70 ? 'bg-busy' : 'bg-idle');

export function ago(iso: string | null | undefined, now: number): string {
  if (!iso) return 'never';
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

/** Schedule line: "08:00", "11:00 · 14:00", "every 5 min", "always on". */
export function jobWhen(j: Job): string {
  if (j.times.length) return j.times.join(' · ');
  if (j.interval) return j.interval % 60 ? `every ${j.interval}s` : `every ${j.interval / 60} min`;
  return j.keep_alive ? 'always on' : 'on demand';
}

// peer policy (hub-wide)

export type PeerPolicy = { saved: boolean; trusted: string[]; allow: Record<string, boolean>; hosts: string[] };
export type PeerPatch = { trusted?: string[]; allow?: Record<string, boolean | null> };

export const pairKey = (from: string, to: string) => `${from}>${to}`;

/** What the hub enforces: no policy = everyone; explicit pair wins; else either side trusted. */
export function peerAllowed(p: PeerPolicy, from: string, to: string): boolean {
  if (!p.saved) return true;
  const explicit = p.allow[pairKey(from, to)];
  if (explicit !== undefined && explicit !== null) return explicit;
  return p.trusted.includes(from) || p.trusted.includes(to);
}

export function peerCell(p: PeerPolicy, from: string, to: string): { allowed: boolean; explicit: boolean } {
  const v = p.allow[pairKey(from, to)];
  return { allowed: peerAllowed(p, from, to), explicit: p.saved && v !== undefined && v !== null };
}

/** Flip one direction. Back to what trust alone gives: drop the explicit entry. */
export function togglePair(p: PeerPolicy, from: string, to: string): PeerPatch {
  const next = !peerAllowed(p, from, to);
  const byTrust = p.trusted.includes(from) || p.trusted.includes(to);
  return { allow: { [pairKey(from, to)]: next === byTrust ? null : next } };
}

export function toggleTrusted(p: PeerPolicy, host: string): PeerPatch {
  const on = p.trusted.includes(host);
  return { trusted: on ? p.trusted.filter((h) => h !== host) : [...p.trusted, host] };
}
