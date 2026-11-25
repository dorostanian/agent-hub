// Settings data: per-assistant snapshot (capabilities + info sections the node pushes) and the
// hub-wide peer policy. Pure helpers only, so they run under node --test.
import type { Schedule } from './jobschedule.ts';

export type Capabilities = {
  agent: 'claude' | 'opencode' | 'codex' | 'copilot' | null;
  providers?: ('claude' | 'opencode' | 'codex' | 'copilot')[];
  version: string | null;
  account: boolean;
  mcp: boolean;
  model: boolean;
  compact: boolean;
  schedules: 'launchd' | null;
  rules: boolean;
  /** the agent CLI's memory dir; null or missing from nodes older than this */
  knowledge?: boolean | null;
  /** model and effort per scheduled job; null or missing from nodes older than this */
  job_settings?: boolean | null;
  /** when a scheduled job runs; null or missing from nodes older than this */
  job_schedule?: boolean | null;
  /** edit, run now and delete hub-later prompts; null or missing from older nodes */
  later?: boolean | null;
  /** the Agent spawn hook (Claude hosts); null or missing from nodes older than this */
  agent_hook?: AgentHook | null;
};

export type AgentHook = {
  installed: boolean;
  settings: string | null;
  model: string | null;
  effort: string | null;
  /** ASSISTANT_DIR in the assistant session; null when the node cannot tell */
  session_env?: boolean | null;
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
/** preferred first: a token or service account, then a CLI login, a local MCP, a cloud MCP last */
export const KINDS = ['api-token', 'service-account', 'cli-oauth', 'local-mcp', 'cloud-mcp'] as const;
export type ConnectorKind = (typeof KINDS)[number];
/** off = not set up on this host (never signed in, not configured, disabled) */
export type Health = 'ok' | 'failing' | 'unknown' | 'off';
export type Connector = {
  name: string;
  kind: ConnectorKind;
  category?: string;
  health: Health;
  error?: string | null;
  detail?: string | null;
  scope?: string | null;
  checked_at?: string | null;
  /** an MCP server the app can switch on or off for this assistant */
  toggle?: boolean;
  /** switched off for this assistant's project */
  disabled?: boolean;
};
export type ConnectorsInfo = Stamped & {
  items?: Connector[];
  checked_at?: string;
  /** switched since the session started: applied when it restarts */
  restart?: string[];
  /** the host's connectors file, when it has one */
  config?: string | null;
  config_error?: string | null;
  /** older nodes: configured MCP servers only, no health */
  servers?: unknown[];
};
export type ConnectorAlert = Pick<Connector, 'name' | 'health' | 'error' | 'category'>;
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
  /** newest outcome a job logged (assistant-compact: skipped, compacted or failed, with why) */
  last_result?: JobResult;
  /** newest outcome that was not a skip */
  last_acted?: JobResult;
};
export type JobResult = { at: string; status: 'skipped' | 'compacted' | 'failed'; reason: string };
/** A scheduled job's subagent model (Agent tool alias) and effort; `default` = the agents setting. */
export const JOB_MODELS = [
  { id: 'default', label: 'Default · agents model' },
  { id: 'haiku', label: 'Haiku · fast' },
  { id: 'sonnet', label: 'Sonnet · balanced' },
  { id: 'opus', label: 'Opus · deep work' },
  { id: 'fable', label: 'Fable' },
] as const;
export const JOB_EFFORTS = [
  { id: 'default', label: 'Default · agents level' },
  { id: 'low', label: 'Low' },
  { id: 'medium', label: 'Medium' },
  { id: 'high', label: 'High' },
  { id: 'xhigh', label: 'Extra high' },
  { id: 'max', label: 'Max' },
] as const;
export type JobModel = (typeof JOB_MODELS)[number]['id'];
export type JobEffort = (typeof JOB_EFFORTS)[number]['id'];
export type JobSetting = { model?: JobModel; effort?: JobEffort; schedule?: Schedule };
/** A change sent to the hub: `schedule: 'default'` restores the installed schedule. */
export type JobPatch = Omit<JobSetting, 'schedule'> & { schedule?: Schedule | 'default' };

/** What a job runs with: its saved model and effort, `default` for what was never set. */
export function jobSetting(jobs: Record<string, JobSetting> | undefined, job: string): Required<Pick<JobSetting, 'model' | 'effort'>> {
  return { model: jobs?.[job]?.model ?? 'default', effort: jobs?.[job]?.effort ?? 'default' };
}

/** A waiting hub-later prompt: id `l3`, local ISO time, the prompt. */
export type LaterItem = { id: string; at: string; prompt: string };
export type SchedulesInfo = Stamped & {
  jobs?: Job[];
  later?: LaterItem[];
  kicked?: { job: string; ok: boolean; at: string };
  later_done?: { id: string; action: 'edit' | 'run' | 'delete'; ok: boolean; error: string | null };
};
export type RulesInfo = Stamped & {
  shared?: { text: string | null; sha: string | null; dirty: boolean | null; ahead: number | null; behind: number | null };
  local?: { exists: boolean; bytes: number };
  /** in hub memory only for a few minutes; null once gone */
  local_text?: string | null;
};
export type Fact = {
  file: string;
  name: string;
  description: string;
  type: string | null;
  /** from the MEMORY.md index line; null when the fact is not in the index */
  title: string | null;
  hook: string | null;
  section: string | null;
  /** null when too large to list */
  body: string | null;
  bytes: number;
  modified: string;
};
export type FactOp = 'add' | 'edit' | 'delete';
export type Proposal = { id: string; op: FactOp; file: string; summary: string; created: string };
export type KnowledgeInfo = Stamped & {
  dir?: string;
  count?: number;
  pending?: number;
  /** in hub memory only for a few minutes; null once gone */
  facts?: Fact[] | null;
  sections?: string[] | null;
  proposals?: Proposal[] | null;
  rejected?: string | null;
};
export type HostInfo = Partial<{
  account: AccountInfo;
  usage: UsageInfo;
  connectors: ConnectorsInfo;
  host: HostInfoPart;
  schedules: SchedulesInfo;
  rules: RulesInfo;
  knowledge: KnowledgeInfo;
}>;
export type InfoPart = keyof HostInfo;
export type HostSettings = { host: string; capabilities: Capabilities | null; info: HostInfo; jobs?: Record<string, JobSetting> };

// tabs

export const HOST_TABS = [
  'chat',
  'effort',
  'host',
  'account',
  'connectors',
  'schedules',
  'rules',
  'knowledge',
  'secrets',
] as const;
export type HostTab = (typeof HOST_TABS)[number];

/** What a tab refreshes. */
export const TAB_PARTS: Record<Exclude<HostTab, 'chat' | 'effort' | 'secrets'>, InfoPart[]> = {
  host: ['host'],
  account: ['account', 'usage'],
  connectors: ['connectors'],
  schedules: ['schedules'],
  rules: ['rules'],
  knowledge: ['knowledge'],
};

/** 'ok' shows the tab, 'off' greys it (the host does not report it), 'update' = older node. */
export function tabState(caps: Capabilities | null | undefined, tab: HostTab): 'ok' | 'off' | 'update' {
  // chat, effort and secrets live on the hub, so they show for any node
  if (tab === 'chat' || tab === 'effort' || tab === 'secrets') return 'ok';
  if (!caps || (tab === 'knowledge' && caps.knowledge == null)) return 'update';
  const on = {
    host: true,
    account: caps.account,
    connectors: true,
    schedules: !!caps.schedules,
    rules: caps.rules,
    knowledge: !!caps.knowledge,
  }[tab];
  return on ? 'ok' : 'off';
}

/** Merge a pushed batch of sections into what the panel holds. */
export function mergeInfo(info: HostInfo | undefined, parts: HostInfo): HostInfo {
  return { ...(info ?? {}), ...parts };
}

// connectors

export const KIND_LABEL: Record<ConnectorKind, string> = {
  'api-token': 'token',
  'service-account': 'service acct',
  'cli-oauth': 'CLI login',
  'local-mcp': 'local MCP',
  'cloud-mcp': 'cloud MCP',
};
/** the node's category order; any other category comes after these, "Other" last */
export const CATEGORIES = [
  'Mail & calendar',
  'Messaging',
  'Tasks & docs',
  'Finance',
  'Secrets',
  'Home & car',
  'Travel',
  'Browser & desktop',
  'Dev & data',
];
export type ConnectorGroup = { category: string; items: Connector[]; failing: number; unknown: number };

export const isAlert = (c: { health: Health }) => c.health === 'failing' || c.health === 'unknown';

const kindRank = (c: Connector) => {
  const i = KINDS.indexOf(c.kind);
  return i < 0 ? KINDS.length : i;
};
const byPreference = (a: Connector, b: Connector) => kindRank(a) - kindRank(b) || a.name.localeCompare(b.name);
const categoryRank = (k: string) => (k === 'Other' ? 1000 : CATEGORIES.includes(k) ? CATEGORIES.indexOf(k) : 500);

const notSetUp = (c: Connector) => c.health === 'off' && !c.disabled;

/** Set-up connectors by category, each sorted by preference then name (switched off ones stay
 * in their category); the ones not set up on this host (off) apart, for one collapsed group. */
export function connectorGroups(items: Connector[] | undefined): { groups: ConnectorGroup[]; off: Connector[] } {
  const by = new Map<string, Connector[]>();
  for (const c of items ?? []) {
    if (notSetUp(c)) continue;
    const k = c.category || 'Other';
    by.set(k, [...(by.get(k) ?? []), c]);
  }
  const groups = [...by]
    .sort(([a], [b]) => categoryRank(a) - categoryRank(b) || a.localeCompare(b))
    .map(([category, list]) => ({
      category,
      items: list.sort(byPreference),
      failing: list.filter((c) => c.health === 'failing').length,
      unknown: list.filter((c) => c.health === 'unknown').length,
    }));
  return { groups, off: (items ?? []).filter(notSetUp).sort(byPreference) };
}

/** The on/off switch's tooltip: what it does, or why this connector cannot be switched here. */
export function toggleHint(c: Connector): string {
  if (c.toggle) return c.disabled ? 'Off for this assistant: turn on (applies on session restart)' : 'Turn off for this assistant (applies on session restart)';
  if (c.scope === 'built-in') return 'Built-in: turn it on or off with /mcp in the session';
  if (c.scope === 'chrome') return 'Chrome is off for every project: turn it on with /chrome in the session';
  if (c.scope === 'cli') return 'A CLI login, not an MCP server: the session cannot switch it off';
  if (c.scope === 'config') return 'From the connectors file, not an MCP server: remove it there';
  return 'Checked by a node without switches: Refresh, or update the node (task node:update)';
}

const MCP_SCOPES = ['claude.ai', 'plugin', 'user', 'local', 'project', 'other'];

/** The list was checked by a node that could not switch connectors yet (before its update, or
 * an older one): MCP servers without the switch flag. */
export const checkedWithoutSwitches = (items: Connector[] | undefined) =>
  (items ?? []).some((c) => c.toggle === undefined && MCP_SCOPES.includes(c.scope ?? ''));

export function connectorCounts(items: Connector[] | undefined): Record<Health, number> {
  const n: Record<Health, number> = { ok: 0, failing: 0, unknown: 0, off: 0 };
  for (const c of items ?? []) n[c.health] = (n[c.health] ?? 0) + 1;
  return n;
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

/** "18:30" for today, else "11-02 18:30"; `at` is the host's local "YYYY-MM-DD HH:MM:SS". */
export function resultWhen(at: string, now = new Date()): string {
  const day = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return at.startsWith(day) ? at.slice(11, 16) : at.slice(5, 16);
}

// knowledge (the assistant's memory facts)

export const FACT_TYPES = ['user', 'feedback', 'project', 'reference'];
const FACT_FILE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.md$/;

export const factLabel = (f: Fact) => f.title || f.name || f.file;
export const validFactFile = (file: string) => FACT_FILE.test(file) && file !== 'MEMORY.md';

/** "Dentist (Dr. Smile)" -> "dentist-dr-smile.md" */
export function factFile(title: string): string {
  const slug = title
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60)
    .replace(/-+$/, '');
  return slug ? `${slug}.md` : '';
}

/** Facts of one type ('' = all) matching every word of the query in any field. */
export function filterFacts(facts: Fact[], type: string, query: string): Fact[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return facts.filter((f) => {
    if (type && f.type !== type) return false;
    const hay = [f.file, f.name, f.title, f.description, f.hook, f.body].join('\n').toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** [type, count] by count, then name; facts without a type count as "other". */
export function factTypes(facts: Fact[]): [string, number][] {
  const n = new Map<string, number>();
  for (const f of facts) n.set(f.type || 'other', (n.get(f.type || 'other') ?? 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

export type FactForm = { file: string; title: string; type: string; description: string; hook: string; section: string; body: string };

export function factForm(f?: Fact | null): FactForm {
  return {
    file: f?.file ?? '',
    title: f ? factLabel(f) : '',
    type: f?.type ?? 'user',
    description: f?.description ?? '',
    hook: f?.hook ?? '',
    section: f?.section ?? '',
    body: f?.body ?? '',
  };
}

export type FactChange = { op: FactOp; file: string } & Partial<Omit<FactForm, 'file'>>;

/** What to send: an add with every field, an edit with only the changed ones (null = no
 * change), a delete with only the file. */
export function factChange(before: Fact | null, form: FactForm, op: FactOp = before ? 'edit' : 'add'): FactChange | null {
  if (op === 'delete') return before ? { op, file: before.file } : null;
  const next = {
    title: form.title.trim(),
    type: form.type,
    description: form.description.trim(),
    hook: form.hook.trim(),
    body: form.body.replace(/\s+$/, ''),
  };
  if (!before) {
    const out: FactChange = { op: 'add', file: form.file.trim(), ...next };
    if (form.section) out.section = form.section;
    if (!out.hook) delete out.hook;
    return out;
  }
  const cur = factForm(before);
  const out: FactChange = { op: 'edit', file: before.file };
  for (const k of ['title', 'type', 'description', 'hook', 'body'] as const) {
    if (next[k] !== (k === 'body' ? cur.body.replace(/\s+$/, '') : cur[k].trim())) out[k] = next[k];
  }
  return Object.keys(out).length > 2 ? out : null;
}

/** Why the form cannot be sent yet ('' = it can). */
export function factProblem(form: FactForm, adding: boolean): string {
  if (adding && !validFactFile(form.file.trim())) return 'File name: letters, digits, - or _, ending in .md';
  if (!form.title.trim()) return 'Add a title';
  if (!form.description.trim()) return 'Add a description';
  if (adding && !form.body.trim()) return 'Add the fact itself';
  return '';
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
