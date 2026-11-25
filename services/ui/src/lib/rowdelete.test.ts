import assert from 'node:assert/strict';
import { test } from 'node:test';
import { agentRows, deleteQuestion, oneRow, rowPreview } from './rowdelete.ts';

const row = (id: number, text: string, worker: string | null, over: Record<string, unknown> = {}) => ({
  id,
  kind: 'notice',
  text,
  html: text,
  reply_to: 5,
  worker,
  thread_id: 3,
  ...over,
});

test('previews a row on one line without the hourglass', () => {
  assert.equal(rowPreview({ html: '⏳ tests <b>pass</b><br>next: push', text: '' }), 'tests pass next: push');
  assert.equal(rowPreview({ html: '', text: '⏳ plain' }), 'plain');
  const long = rowPreview({ html: `⏳ ${'x'.repeat(200)}`, text: '' }, 20);
  assert.equal(long.length, 20);
  assert.ok(long.endsWith('…'));
});

test('a single row only for a sent progress row', () => {
  assert.deepEqual(oneRow('mac', row(9, '⏳ built &amp; tested', 'Fix CI')), {
    host: 'mac',
    thread: 3,
    name: 'Fix CI',
    count: 1,
    id: 9,
    preview: 'built & tested',
  });
  assert.equal(oneRow('mac', row(9, 'hello', 'Fix CI', { kind: 'text' })), null);
  assert.equal(oneRow('mac', row(-1, '⏳ x', 'Fix CI')), null);
});

test('asks with the count and the agent', () => {
  assert.equal(deleteQuestion({ name: 'Fix CI', count: 12 }), 'Delete 12 rows from Fix CI? This cannot be undone.');
  assert.equal(deleteQuestion({ name: 'Fix CI', count: 1 }), 'Delete 1 row from Fix CI? This cannot be undone.');
  assert.equal(deleteQuestion({ name: 'Fix CI', count: 1, id: 4 }), 'Delete this row from Fix CI? This cannot be undone.');
});

test('all rows of an agent: the open thread, or the thread of its latest row', () => {
  const list = [row(1, '⏳ a', 'Fix CI'), row(2, '⏳ b', 'Deploy'), row(3, '⏳ c', 'Fix CI', { thread_id: 8 })];
  const mixed = [...list, row(4, 'typed to it', 'Fix CI', { kind: 'text' }), row(5, '⏳ d', null), row(6, '⏳ e', 'Fix CI')];
  assert.equal(agentRows('mac', mixed, 'Fix CI', 3)?.count, 3); // progress rows only
  assert.equal(agentRows('mac', mixed, 'worker w5', 3)?.count, 1); // unnamed: worker w<request>
  assert.deepEqual(agentRows('mac', list.slice(0, 2), 'Fix CI', 3), { host: 'mac', thread: 3, name: 'Fix CI', count: 1 });
  assert.deepEqual(agentRows('mac', list, 'Fix CI', 'all'), { host: 'mac', thread: 8, name: 'Fix CI', count: 1 });
  assert.equal(agentRows('mac', list, 'Nope', 3), null);
});
