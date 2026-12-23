import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CLAUDE_MODELS, COPILOT_MODELS, DEFAULT_CLAUDE_MODELS, DEFAULT_COPILOT_MODELS, DEFAULT_EFFORT, LEVELS, bars, hostState, isLevel, levelTone, shortModel, needsYouCount, processCounts, workCount } from './effort.ts';

test('defaults: main low, agents xhigh, not saved', () => {
  assert.deepEqual(DEFAULT_EFFORT, { main: 'low', agents: 'xhigh', max_agents: 6, saved: false });
  assert.deepEqual([...LEVELS], ['low', 'medium', 'high', 'xhigh', 'max']);
});

test('Claude models: default leaves both alone, ids match the hub list', () => {
  assert.deepEqual(DEFAULT_CLAUDE_MODELS, { main: 'default', agents: 'default' });
  assert.deepEqual(
    CLAUDE_MODELS.map((m) => m.id),
    ['default', 'claude-haiku-5-5', 'claude-sonnet-5-5', 'claude-opus-5-6', 'claude-opus-5-5', 'claude-fable-5-2', 'claude-fable-5-1'],
  );
});

test('Copilot models: dotted ids that match the hub list, Sonnet main and Opus subagents', () => {
  assert.deepEqual(DEFAULT_COPILOT_MODELS, { main: 'claude-sonnet-5.5', agents: 'claude-opus-5.5' });
  assert.deepEqual(
    COPILOT_MODELS.map((m) => m.id),
    ['gpt-6.1-sol', 'gpt-6-sol', 'gpt-6-luna', 'gpt-6-astra', 'gpt-5.6-sol', 'gpt-5.6-terra', 'gpt-5.6-luna', 'gpt-5.5', 'gpt-5.4', 'gpt-5.4-mini', 'gpt-5.3-codex', 'gpt-5-mini', 'claude-sonnet-5.5', 'claude-sonnet-5', 'claude-fable-5.2', 'claude-fable-5.1', 'claude-fable-5', 'claude-opus-5.6', 'claude-opus-5.5', 'claude-opus-5', 'claude-opus-4.8', 'claude-opus-4.8-fast', 'claude-sonnet-4.6', 'claude-haiku-5.5', 'claude-haiku-4.5', 'mai-code-1.1-flash', 'gemini-4-argon', 'gemini-3.8-flash', 'gemini-3.7-flash', 'grok-4.7', 'grok-4.6', 'grok-4.5', 'kimi-k3'],
  );
});

test('level bars, tone and validation', () => {
  assert.equal(bars('low'), 1);
  assert.equal(bars('xhigh'), 4);
  assert.equal(bars('max'), 5);
  assert.equal(bars(null), 1);
  assert.equal(levelTone('low'), 'text-idle');
  assert.equal(levelTone('nope'), 'text-mute');
  assert.ok(isLevel('high') && !isLevel('turbo'));
});

test('idle master with running work subagents shows as working, processes do not', () => {
  const base = { online: true, master_state: 'idle' };
  assert.equal(hostState(base), 'idle');
  assert.equal(hostState({ ...base, agents: { active: [{ kind: 'work' }] } }), 'working');
  // background shells (dev servers, tunnels) are processes, not work
  assert.equal(hostState({ ...base, agents: { active: [], background: 6 } }), 'idle');
  // scheduled jobs alone stay quiet
  assert.equal(hostState({ ...base, agents: { active: [{ kind: 'scheduled' }] } }), 'idle');
  // busy and offline win
  assert.equal(hostState({ ...base, master_state: 'busy', agents: { active: [{}] } }), 'busy');
  assert.equal(hostState({ ...base, online: false, agents: { active: [{}] } }), 'offline');
});

test('work count: busy master plus work subagents, never processes or scheduled jobs', () => {
  const agents = { active: [{ kind: 'work' }, { kind: 'scheduled' }], background: 6 };
  assert.equal(workCount({ online: true, master_state: 'idle', agents }), 1);
  assert.equal(workCount({ online: true, master_state: 'busy', agents }), 2);
  assert.equal(workCount({ online: true, master_state: 'busy', activity: { kind: 'scheduled' }, agents }), 1);
  assert.equal(workCount({ online: true, master_state: 'busy' }), 1);
});

test('process counts: named running shells, footer count as the floor', () => {
  const procs = [{ running: true }, { running: true }, { running: false }];
  const h = (background: number | undefined, processes = procs) => ({
    online: true,
    master_state: 'idle',
    agents: { background, processes },
  });
  assert.deepEqual(processCounts(h(6)), { named: 2, other: 4, total: 6 });
  // footer hidden or lower (e.g. a dialog covers it): the named ones still count
  assert.deepEqual(processCounts(h(0)), { named: 2, other: 0, total: 2 });
  assert.deepEqual(processCounts(h(undefined, [])), { named: 0, other: 0, total: 0 });
});

test('idle with nothing running but items under Working on shows as waiting', () => {
  const status_html = '🛠 <b>Working on</b>\n• PR #12 waiting on CI\n\n✅ <b>Done today</b>\n• a';
  const base = { online: true, master_state: 'idle', status_html };
  assert.equal(hostState(base), 'waiting');
  assert.equal(hostState({ ...base, status_html: '🛠 <b>Working on</b>\n\n✅ <b>Done today</b>\n• a' }), 'idle');
  assert.equal(hostState({ ...base, status_html: '🛠 <b>Working on</b>\n• Nothing in flight\n✅ <b>Done today</b>\n• a' }), 'idle');
  assert.equal(hostState({ ...base, status_html: '<b>🛠 Working on</b>\n• Nothing active\n<b>✅ Done today</b>\n• a' }), 'idle');
  // real work, busy, compacting and offline win
  assert.equal(hostState({ ...base, agents: { active: [{ kind: 'work' }] } }), 'working');
  assert.equal(hostState({ ...base, master_state: 'busy' }), 'busy');
  assert.equal(hostState({ ...base, master_state: 'compacting' }), 'compacting');
  assert.equal(hostState({ ...base, online: false }), 'offline');
  // background processes alone do not end the wait
  assert.equal(hostState({ ...base, agents: { active: [], background: 3 } }), 'waiting');
});

test('needsYouCount counts open waiting items only', () => {
  const base = { online: true, master_state: 'idle' };
  assert.equal(needsYouCount(base), 0);
  assert.equal(needsYouCount({ ...base, status_waiting: [{ answer: null }, { answer: 'yes' }, {}] }), 2);
  // replied to or dismissed: gone from the bell and the sidebar, so no bell on the pill either
  assert.equal(needsYouCount({ ...base, status_waiting: [{ reply: 'paid' }, { dismissed: true }, {}] }), 1);
});

test('idle host whose Working on says "Nothing active" gets no waiting line (no hourglass)', async () => {
  const { hostLine } = await import('./status.ts');
  const h = { online: true, master_state: 'idle', status_html: '<b>🛠 Working on</b>\n• Nothing active\n<b>✅ Done today</b>\n• shipped X' };
  const st = hostState(h);
  assert.equal(st, 'idle');
  assert.deepEqual(hostLine(h, st), { kind: 'done', text: 'shipped X', more: 0 });
  assert.equal(hostLine({ ...h, status_html: '<b>🛠 Working on</b>\n• Nothing active' }, st).kind, 'state');
});

test('shortModel: family name, else id without claude- or date noise', () => {
  assert.equal(shortModel('claude-opus-5-5'), 'opus');
  assert.equal(shortModel('claude-sonnet-5-5[1m]'), 'sonnet');
  assert.equal(shortModel('claude-3-5-haiku-20241022'), 'haiku');
  assert.equal(shortModel('fable'), 'fable');
  assert.equal(shortModel('gpt-6.1-sol'), 'gpt-6.1-sol');
  assert.equal(shortModel(null), '');
});

test('hookProblem flags a missing, stale or unloaded subagent hook', async () => {
  const { hookProblem } = await import('./effort.ts');
  const saved = { main: 'low', agents: 'high', saved: true, claude: { main: 'default', agents: 'claude-opus-5-5' } } as const;
  const ok = { installed: true, settings: '/x/settings.json', model: 'opus', effort: 'high', session_env: true };
  assert.equal(hookProblem(ok, saved), null);
  assert.equal(hookProblem(null, saved), null);
  assert.equal(hookProblem(ok, { ...saved, saved: false }), null);
  assert.equal(hookProblem({ ...ok, session_env: null }, saved), null);
  assert.equal(hookProblem({ ...ok, installed: false }, saved), 'not in the CLI settings');
  assert.equal(hookProblem({ ...ok, session_env: false }, saved), 'ASSISTANT_DIR not set in the session');
  assert.equal(hookProblem({ ...ok, effort: 'xhigh' }, saved), 'settings file out of date');
  assert.equal(hookProblem({ ...ok, model: null }, saved), 'settings file out of date');
  assert.equal(hookProblem({ ...ok, model: null }, { ...saved, claude: undefined }), null);
});
