import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isProgress, workerHue, workerName, workerRequest } from './worker.ts';

const row = (text: string, reply_to: number | null, worker?: string | null) => ({ kind: 'notice', text, reply_to, worker });

test('names the worker, falling back to its request for old rows', () => {
  assert.equal(workerName(row('⏳ built', 5, 'Restart leanline demo')), 'Restart leanline demo');
  assert.equal(workerName(row('⏳ built', 5)), 'worker w5');
  assert.equal(workerName(row('⏳ built', 5, '  ')), 'worker w5');
  assert.equal(workerName(row('queued', 5, 'x')), null);
  assert.equal(isProgress({ kind: 'text', text: '⏳ x', reply_to: 1 }), false);
});

test('gives each worker a stable soft hue', () => {
  assert.equal(workerHue('a'), workerHue('a'));
  assert.equal(workerHue('Fix CI') % 30, 0);
  assert.ok(new Set(['a', 'b', 'c', 'd'].map(workerHue)).size > 1);
});

test('finds the request a worker reports on, newest first', () => {
  const msgs = [row('⏳ a', 3, 'Fix CI'), row('⏳ b', 7, 'Other'), row('⏳ c', 9, 'Fix CI'), { kind: 'text', text: 'hi', reply_to: null }];
  assert.equal(workerRequest(msgs, 'Fix CI'), 9);
  assert.equal(workerRequest(msgs, 'Nope'), null);
});
