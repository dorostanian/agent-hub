import assert from 'node:assert/strict';
import { test } from 'node:test';
import { agents, ALL, loadFilter, matches, saveFilter } from './rowfilter.ts';

const me = { kind: 'text', text: 'do it', reply_to: null, direction: 'in' as const };
const peer = { ...me, peer: 'other' };
const reply = { kind: 'text', text: 'done', reply_to: 1, direction: 'out' as const };
const fix = { kind: 'notice', text: '⏳ tests pass', reply_to: 1, direction: 'out' as const, worker: 'Fix CI' };
const old = { kind: 'notice', text: '⏳ built', reply_to: 2, direction: 'out' as const };
const rows = [me, peer, reply, fix, old];
const shown = (show: string, mine = false) => rows.filter((m) => matches(m, { show, mine }));

test('filters rows by messages, subagent work or one agent', () => {
  assert.deepEqual(shown('all'), rows);
  assert.deepEqual(shown('messages'), [me, peer, reply]);
  assert.deepEqual(shown('work'), [fix, old]);
  assert.deepEqual(shown('agent:Fix CI'), [fix]);
  assert.deepEqual(shown('agent:worker w2'), [old]);
  assert.deepEqual(shown('agent:nope'), []);
});

test('keeps the user messages with work rows when asked, not peer ones', () => {
  assert.deepEqual(shown('work', true), [me, fix, old]);
  assert.deepEqual(shown('agent:Fix CI', true), [me, fix]);
  assert.deepEqual(shown('messages', true), [me, peer, reply]);
});

test('lists agents with counts in first-seen order', () => {
  assert.deepEqual(agents([...rows, fix]), [['Fix CI', 2], ['worker w2', 1]]);
  assert.deepEqual(agents([me, reply]), []);
});

test('stores the filter per thread, All drops it, broken storage falls back', () => {
  const data = new Map<string, string>();
  (globalThis as any).localStorage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => data.set(k, v),
    removeItem: (k: string) => data.delete(k),
  };
  assert.deepEqual(loadFilter('m', 4), ALL);
  saveFilter('m', 4, { show: 'agent:Fix CI', mine: true });
  assert.deepEqual(loadFilter('m', 4), { show: 'agent:Fix CI', mine: true });
  assert.deepEqual(loadFilter('m', 5), ALL);
  saveFilter('m', 4, ALL);
  assert.equal(data.size, 0);
  data.set('rowfilter:m|4', '{bad');
  assert.deepEqual(loadFilter('m', 4), ALL);
  delete (globalThis as any).localStorage;
  assert.deepEqual(loadFilter('m', 4), ALL);
  saveFilter('m', 4, ALL);
});
