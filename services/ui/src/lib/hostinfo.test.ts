import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  ago,
  connectorRows,
  contextPct,
  fmtTokens,
  jobWhen,
  mergeInfo,
  peerAllowed,
  peerCell,
  pctTone,
  tabState,
  toggleTrusted,
  togglePair,
  type Capabilities,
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
  assert.equal(tabState(CAPS, 'connectors'), 'off');
  assert.equal(tabState(CAPS, 'schedules'), 'off');
  assert.equal(tabState({ ...CAPS, schedules: 'launchd' }, 'schedules'), 'ok');
  assert.equal(tabState(CAPS, 'host'), 'ok');
  assert.equal(tabState(null, 'host'), 'update');
  assert.equal(tabState(undefined, 'rules'), 'update');
  assert.equal(tabState(null, 'chat'), 'ok');
});

test('merge keeps other sections', () => {
  const a = mergeInfo({ host: { model: 'm1' }, rules: { local_text: 'x' } }, { host: { model: 'm2' } });
  assert.deepEqual(a, { host: { model: 'm2' }, rules: { local_text: 'x' } });
  assert.deepEqual(mergeInfo(undefined, { usage: { plan: 'p' } }), { usage: { plan: 'p' } });
});

test('connector rows merge config with live status', () => {
  const rows = connectorRows(
    {
      servers: [
        { name: 'gist', scope: 'user', type: 'http' },
        { name: 'proj', scope: 'project', type: 'stdio' },
      ],
      disabled_mcpjson: ['proj'],
    },
    {
      servers: [
        { name: 'gist', status: 'connected', label: 'Connected' },
        { name: 'claude.ai Gmail', status: 'needs_auth', label: 'Needs authentication' },
      ],
    },
  );
  assert.deepEqual(rows, [
    { name: 'gist', scope: 'user', type: 'http', off: false, status: 'connected', label: 'Connected' },
    { name: 'proj', scope: 'project', type: 'stdio', off: true, status: null, label: null },
    { name: 'claude.ai Gmail', scope: 'other', type: null, off: false, status: 'needs_auth', label: 'Needs authentication' },
  ]);
  assert.deepEqual(connectorRows(undefined, undefined), []);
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
