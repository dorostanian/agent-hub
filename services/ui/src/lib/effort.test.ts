import assert from 'node:assert/strict';
import { test } from 'node:test';
import { DEFAULT_EFFORT, LEVELS, backgroundCount, bars, hostState, isLevel, levelTone } from './effort.ts';

test('defaults: main low, agents xhigh, not saved', () => {
  assert.deepEqual(DEFAULT_EFFORT, { main: 'low', agents: 'xhigh', saved: false });
  assert.deepEqual([...LEVELS], ['low', 'medium', 'high', 'xhigh', 'max']);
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

test('idle master with running subagents or shells shows as working', () => {
  const base = { online: true, master_state: 'idle' };
  assert.equal(hostState(base), 'idle');
  assert.equal(hostState({ ...base, agents: { active: [{ kind: 'work' }] } }), 'working');
  assert.equal(hostState({ ...base, agents: { active: [], background: 1 } }), 'working');
  // scheduled jobs alone stay quiet
  assert.equal(hostState({ ...base, agents: { active: [{ kind: 'scheduled' }] } }), 'idle');
  assert.equal(backgroundCount({ ...base, agents: { active: [{ kind: 'work' }, { kind: 'scheduled' }], background: 2 } }), 3);
  // busy and offline win
  assert.equal(hostState({ ...base, master_state: 'busy', agents: { active: [{}] } }), 'busy');
  assert.equal(hostState({ ...base, online: false, agents: { active: [{}] } }), 'offline');
});
