import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  ago,
  HOST_TABS,
  checkedWithoutSwitches,
  connectorCounts,
  connectorGroups,
  factChange,
  factFile,
  factForm,
  factProblem,
  factTypes,
  filterFacts,
  validFactFile,
  contextPct,
  fmtTokens,
  JOB_EFFORTS,
  JOB_MODELS,
  jobSetting,
  jobWhen,
  mergeInfo,
  peerAllowed,
  peerCell,
  pctTone,
  resultWhen,
  toggleHint,
  tabState,
  toggleTrusted,
  togglePair,
  type Capabilities,
  type Connector,
  type Fact,
  type Job,
  type PeerPolicy,
} from './hostinfo.ts';

const CAPS: Capabilities = {
  agent: 'claude',
  version: '2.1.312',
  account: true,
  mcp: false,
  model: true,
  compact: true,
  schedules: null,
  rules: true,
};

test('tab state follows capabilities; older node asks for an update', () => {
  assert.equal(tabState(CAPS, 'account'), 'ok');
  // connectors: every node reports them (MCP, CLIs, its connectors file), mcp or not
  assert.equal(tabState(CAPS, 'connectors'), 'ok');
  assert.equal(tabState(CAPS, 'schedules'), 'off');
  assert.equal(tabState({ ...CAPS, schedules: 'launchd' }, 'schedules'), 'ok');
  assert.equal(tabState(CAPS, 'host'), 'ok');
  assert.equal(tabState(null, 'host'), 'update');
  assert.equal(tabState(undefined, 'rules'), 'update');
  assert.equal(tabState(null, 'chat'), 'ok');
  // effort is stored on the hub per assistant: always shown, right after chat
  assert.equal(tabState(null, 'effort'), 'ok');
  assert.equal(HOST_TABS[1], 'effort');
});

test('merge keeps other sections', () => {
  const a = mergeInfo({ host: { model: 'm1' }, rules: { local_text: 'x' } }, { host: { model: 'm2' } });
  assert.deepEqual(a, { host: { model: 'm2' }, rules: { local_text: 'x' } });
  assert.deepEqual(mergeInfo(undefined, { usage: { plan: 'p' } }), { usage: { plan: 'p' } });
});

test('connectors by category, preferred kind first, off ones apart', () => {
  const c = (name: string, kind: Connector['kind'], health: Connector['health'], category?: string): Connector => ({
    name,
    kind,
    health,
    category,
  });
  const items = [
    c('superhuman', 'cloud-mcp', 'failing', 'Mail & calendar'),
    c('Google (gog)', 'cli-oauth', 'ok', 'Mail & calendar'),
    c('weird', 'local-mcp', 'unknown'),
    c('Telegram bot', 'api-token', 'ok', 'Messaging'),
    c('claude.ai Slack', 'cloud-mcp', 'ok', 'Messaging'),
    c('Garden', 'api-token', 'ok', 'Garden'),
    c('plugin:x:canva', 'cloud-mcp', 'off', 'Other'),
    c('claude.ai Tavily', 'cloud-mcp', 'off', 'Other'),
  ];
  const { groups, off } = connectorGroups(items);
  assert.deepEqual(
    groups.map((g) => [g.category, g.items.map((i) => i.name), g.failing, g.unknown]),
    [
      ['Mail & calendar', ['Google (gog)', 'superhuman'], 1, 0],
      ['Messaging', ['Telegram bot', 'claude.ai Slack'], 0, 0],
      ['Garden', ['Garden'], 0, 0],
      ['Other', ['weird'], 0, 1],
    ],
  );
  assert.deepEqual(
    off.map((i) => i.name),
    ['claude.ai Tavily', 'plugin:x:canva'],
  );
  assert.deepEqual(connectorCounts(items), { ok: 4, failing: 1, unknown: 1, off: 2 });
  assert.deepEqual(connectorGroups(undefined), { groups: [], off: [] });
});

test('switched off connectors stay in their category, greyed; hints say why one cannot switch', () => {
  const slack: Connector = { name: 'claude.ai Slack', kind: 'cloud-mcp', health: 'off', error: 'disabled', category: 'Messaging', toggle: true, disabled: true };
  const tavily: Connector = { name: 'claude.ai Tavily', kind: 'cloud-mcp', health: 'off', category: 'Other', toggle: true };
  const { groups, off } = connectorGroups([slack, tavily]);
  assert.deepEqual(groups.map((g) => [g.category, g.items.map((i) => i.name), g.failing, g.unknown]), [['Messaging', ['claude.ai Slack'], 0, 0]]);
  assert.deepEqual(off.map((i) => i.name), ['claude.ai Tavily']);
  assert.match(toggleHint(slack), /turn on/);
  assert.match(toggleHint(tavily), /Turn off/);
  const base = { kind: 'local-mcp', health: 'ok' } as const;
  assert.match(toggleHint({ ...base, name: 'computer-use', scope: 'built-in' }), /\/mcp/);
  assert.match(toggleHint({ ...base, name: 'claude-in-chrome', scope: 'chrome' }), /\/chrome/);
  assert.match(toggleHint({ ...base, name: 'gog', kind: 'cli-oauth', scope: 'cli' }), /not an MCP server/);
  assert.match(toggleHint({ ...base, name: 'Bot', kind: 'api-token', scope: 'config' }), /connectors file/);
  assert.match(toggleHint({ ...base, name: 'old', scope: 'user' }), /Refresh.*node:update/);
});

test('a list checked by a node without switches is told apart', () => {
  const old: Connector = { name: 'railway', kind: 'local-mcp', health: 'failing', scope: 'user' };
  const cli: Connector = { name: 'gh', kind: 'cli-oauth', health: 'ok', scope: 'cli' };
  assert.equal(checkedWithoutSwitches([cli, old]), true);
  assert.equal(checkedWithoutSwitches([cli, { ...old, toggle: true, disabled: false }]), false);
  assert.equal(checkedWithoutSwitches([cli, { ...old, scope: 'built-in' }]), false);
  assert.equal(checkedWithoutSwitches(undefined), false);
});

test('tokens, context and tones', () => {
  assert.equal(fmtTokens(950), '950');
  assert.equal(fmtTokens(118_400), '118k');
  assert.equal(fmtTokens(1_250_000), '1.3M');
  assert.equal(fmtTokens(null), '?');
  assert.equal(contextPct({ context_tokens: 60_000, compact_at: 120_000 }), 50);
  assert.equal(contextPct({ context_tokens: 200_000, compact_at: 120_000 }), 100);
  assert.equal(contextPct({ context_tokens: null, compact_at: 120_000 }), null);
  assert.equal(contextPct(undefined), null);
  assert.equal(pctTone(10), 'bg-idle');
  assert.equal(pctTone(75), 'bg-busy');
  assert.equal(pctTone(95), 'bg-danger');
});

test('ago and job schedule text', () => {
  const now = Date.parse('2026-10-29T10:00:00Z');
  assert.equal(ago('2026-10-29T09:59:30Z', now), 'just now');
  assert.equal(ago('2026-10-29T09:45:00Z', now), '15m ago');
  assert.equal(ago('2026-10-29T07:00:00Z', now), '3h ago');
  assert.equal(ago(null, now), 'never');
  const job = (o: Partial<Job>): Job => ({ job: 'x', label: 'l', times: [], interval: null, keep_alive: false, prompt: null, runnable: false, loaded: true, ...o });
  assert.equal(jobWhen(job({ times: ['11:00', '14:00'] })), '11:00 · 14:00');
  assert.equal(jobWhen(job({ interval: 300 })), 'every 5 min');
  assert.equal(jobWhen(job({ interval: 45 })), 'every 45s');
  assert.equal(jobWhen(job({ keep_alive: true })), 'always on');
  assert.equal(jobWhen(job({})), 'on demand');
  const day = new Date(2026, 10, 3, 21, 0);
  assert.equal(resultWhen('2026-11-03 18:30:01', day), '18:30');
  assert.equal(resultWhen('2026-11-02 18:30:01', day), '11-02 18:30');
});

const POLICY: PeerPolicy = {
  saved: true,
  trusted: ['personal'],
  allow: { 'mondrio>bmw': false, 'bmw>mondrio': false, 'mondrio>personal': false },
  hosts: ['bmw', 'mondrio', 'newbie', 'personal'],
};

test('peer policy: unsaved allows all, explicit wins, else trusted side', () => {
  assert.ok(peerAllowed({ ...POLICY, saved: false, trusted: [] }, 'mondrio', 'bmw'));
  assert.ok(!peerAllowed(POLICY, 'mondrio', 'bmw'));
  assert.ok(!peerAllowed(POLICY, 'mondrio', 'personal'));
  assert.ok(peerAllowed(POLICY, 'personal', 'mondrio'));
  assert.ok(peerAllowed(POLICY, 'newbie', 'personal'));
  assert.ok(!peerAllowed(POLICY, 'newbie', 'bmw'));
  assert.deepEqual(peerCell(POLICY, 'mondrio', 'personal'), { allowed: false, explicit: true });
  assert.deepEqual(peerCell(POLICY, 'newbie', 'bmw'), { allowed: false, explicit: false });
});

test('peer toggles: flip one direction, drop the entry when it matches trust', () => {
  // blocked by trust rule: allow explicitly
  assert.deepEqual(togglePair(POLICY, 'newbie', 'bmw'), { allow: { 'newbie>bmw': true } });
  // explicit block against a trusted side: back to the trust default
  assert.deepEqual(togglePair(POLICY, 'mondrio', 'personal'), { allow: { 'mondrio>personal': null } });
  // allowed by trust: block explicitly
  assert.deepEqual(togglePair(POLICY, 'personal', 'bmw'), { allow: { 'personal>bmw': false } });
  assert.deepEqual(toggleTrusted(POLICY, 'bmw'), { trusted: ['personal', 'bmw'] });
  assert.deepEqual(toggleTrusted(POLICY, 'personal'), { trusted: [] });
});

const FACT: Fact = {
  file: 'wife-sanaz.md',
  name: 'wife-sanaz',
  description: 'Wife Sanaz, phone',
  type: 'user',
  title: 'Wife Sanaz',
  hook: 'Sanaz, phone',
  section: 'People',
  body: 'Sanaz, +31 6 0000.\n',
  bytes: 200,
  modified: '2026-10-29T10:00:00Z',
};
const FACTS: Fact[] = [
  FACT,
  { ...FACT, file: 'tea.md', name: 'tea', title: null, type: 'feedback', description: 'Likes tea', hook: null, body: 'Earl Grey' },
  { ...FACT, file: 'repo.md', name: 'repo', title: 'Repo', type: 'project', description: 'agent-hub repo', body: null },
  { ...FACT, file: 'loose.md', name: 'loose', title: null, type: null, description: '', body: 'x' },
];

test('knowledge tab: greyed without a memory dir, update for older nodes', () => {
  assert.equal(tabState({ ...CAPS, knowledge: true }, 'knowledge'), 'ok');
  assert.equal(tabState({ ...CAPS, knowledge: false }, 'knowledge'), 'off');
  assert.equal(tabState(CAPS, 'knowledge'), 'update');
  assert.equal(tabState({ ...CAPS, knowledge: null }, 'knowledge'), 'update');
  assert.equal(tabState(CAPS, 'rules'), 'ok');
});

test('facts filter by type and every search word over all fields', () => {
  assert.deepEqual(filterFacts(FACTS, '', '').length, 4);
  assert.deepEqual(filterFacts(FACTS, 'user', '').map((f) => f.file), ['wife-sanaz.md']);
  assert.deepEqual(filterFacts(FACTS, '', 'earl').map((f) => f.file), ['tea.md']);
  assert.deepEqual(filterFacts(FACTS, '', 'SANAZ +31').map((f) => f.file), ['wife-sanaz.md']);
  assert.deepEqual(filterFacts(FACTS, 'feedback', 'sanaz'), []);
  assert.deepEqual(factTypes(FACTS), [['feedback', 1], ['other', 1], ['project', 1], ['user', 1]]);
});

test('fact file names: slug from the title, .md only, never the index or a path', () => {
  assert.equal(factFile('Dentist (Dr. Smile)'), 'dentist-dr-smile.md');
  assert.equal(factFile('Café Zoë'), 'cafe-zoe.md');
  assert.equal(factFile('!!!'), '');
  assert.ok(validFactFile('dentist.md'));
  for (const bad of ['MEMORY.md', '../x.md', 'a/b.md', 'x.txt', '.x.md', '']) assert.ok(!validFactFile(bad), bad);
});

test('fact change: add sends all fields, edit only what changed, delete only the file', () => {
  const add = { ...factForm(), file: 'tea.md', title: 'Tea', description: 'Likes tea', body: 'Earl Grey\n', section: 'People' };
  assert.deepEqual(factChange(null, add), {
    op: 'add',
    file: 'tea.md',
    title: 'Tea',
    type: 'user',
    description: 'Likes tea',
    body: 'Earl Grey',
    section: 'People',
  });
  const form = factForm(FACT);
  assert.equal(form.title, 'Wife Sanaz');
  assert.equal(factChange(FACT, form), null);
  assert.deepEqual(factChange(FACT, { ...form, body: 'Sanaz, +31 6 1111.' }), {
    op: 'edit',
    file: 'wife-sanaz.md',
    body: 'Sanaz, +31 6 1111.',
  });
  assert.deepEqual(factChange(FACT, { ...form, type: 'reference', description: ' New ' }), {
    op: 'edit',
    file: 'wife-sanaz.md',
    type: 'reference',
    description: 'New',
  });
  assert.deepEqual(factChange(FACT, form, 'delete'), { op: 'delete', file: 'wife-sanaz.md' });
  // a fact outside the index gets a title from its name
  assert.equal(factForm(FACTS[1]).title, 'tea');
});

test('fact form problems', () => {
  const ok = { ...factForm(), file: 'tea.md', title: 'Tea', description: 'd', body: 'b' };
  assert.equal(factProblem(ok, true), '');
  assert.match(factProblem({ ...ok, file: 'MEMORY.md' }, true), /File name/);
  assert.match(factProblem({ ...ok, body: ' ' }, true), /fact itself/);
  assert.equal(factProblem({ ...ok, body: '' }, false), '');
  assert.match(factProblem({ ...ok, description: '' }, false), /description/);
});

test('job settings: saved values, default for what was never set', () => {
  assert.deepEqual(jobSetting(undefined, 'mailwatch'), { model: 'default', effort: 'default' });
  const jobs = { mailwatch: { model: 'sonnet', effort: 'medium' }, checkin: { effort: 'high' } } as const;
  assert.deepEqual(jobSetting(jobs, 'mailwatch'), { model: 'sonnet', effort: 'medium' });
  assert.deepEqual(jobSetting(jobs, 'checkin'), { model: 'default', effort: 'high' });
  assert.deepEqual(jobSetting(jobs, 'brief'), { model: 'default', effort: 'default' });
  // the choices start with default and match what the hub accepts
  assert.deepEqual(JOB_MODELS.map((m) => m.id), ['default', 'haiku', 'sonnet', 'opus', 'fable']);
  assert.deepEqual(JOB_EFFORTS.map((l) => l.id), ['default', 'low', 'medium', 'high', 'xhigh', 'max']);
});
