import assert from 'node:assert/strict';
import { test } from 'node:test';
import { agentId, agents, endedAgentId, ALL, filterRows, loadAgentListHidden, loadFilter, matches, saveAgentListHidden, saveFilter, selectedAgent, toggleAgent } from './rowfilter.ts';

const me = { id: 1, kind: 'text', text: 'do it', reply_to: null, direction: 'in' as const };
const peer = { ...me, id: 2, peer: 'other' };
const reply = { id: 3, kind: 'text', text: 'done', reply_to: 1, direction: 'out' as const };
const fix = { id: 4, kind: 'notice', text: '⏳ tests pass', reply_to: 1, direction: 'out' as const, worker: 'Fix CI' };
const old = { id: 5, kind: 'notice', text: '⏳ built', reply_to: 2, direction: 'out' as const };
const rows = [me, peer, reply, fix, old];
const shown = (show: string, mine = false) => rows.filter((m) => matches(m, { show, mine, me: false }));

test('filters rows by messages, subagent work or one agent', () => {
  assert.deepEqual(shown('all'), rows);
  assert.deepEqual(shown('messages'), [me, peer, reply]);
  assert.deepEqual(shown('work'), [fix, old]);
  assert.deepEqual(shown('agent:Fix CI'), [fix]);
  assert.deepEqual(shown('agent:worker w2'), [old]);
  assert.deepEqual(shown('agent:nope'), []);
});

test('brings each agent request and the assistant replies to it, once, in thread order', () => {
  const other = { id: 6, kind: 'text', text: 'unrelated', reply_to: null, direction: 'in' as const };
  const busy = { id: 7, kind: 'notice', text: '👨‍💻 busy', reply_to: 1, direction: 'out' as const };
  const fix2 = { ...fix, id: 8, text: '⏳ done' };
  const result = { id: 9, kind: 'text', text: 'pushed abc', reply_to: 1, direction: 'out' as const };
  const list = [me, peer, reply, fix, old, other, busy, fix2, result];
  const rows2 = (show: string, mine: boolean) => filterRows(list, { show, mine, me: false }).map(({ m, ctx }) => [m.id, ctx]);
  assert.deepEqual(rows2('agent:Fix CI', true), [[1, 'request'], [3, 'reply'], [4, null], [8, null], [9, 'reply']]);
  assert.deepEqual(rows2('agent:Fix CI', false), [[4, null], [8, null]]);
  assert.deepEqual(rows2('work', true), [[1, 'request'], [2, 'request'], [3, 'reply'], [4, null], [5, null], [8, null], [9, 'reply']]);
  assert.deepEqual(rows2('messages', true), list.filter((m) => !m.text.startsWith('⏳')).map((m) => [m.id, null]));
  assert.equal(filterRows(list, ALL).length, list.length);
});

test('lists agents with counts and last time, the one with the latest row first', () => {
  const fix2 = { ...fix, id: 6 };
  assert.deepEqual(agents([...rows, fix2]), [['Fix CI', 2, ''], ['worker w2', 1, '']]);
  assert.deepEqual(agents(rows), [['worker w2', 1, ''], ['Fix CI', 1, '']]);
  assert.deepEqual(agents([me, reply]), []);
  const at = (m: object, created_at: string) => ({ ...m, created_at }) as typeof fix;
  const timed = [at(fix, '2026-11-25T10:00:00Z'), at(old, '2026-11-25T11:00:00Z'), at({ ...fix, id: 6 }, '2026-11-25T12:00:00Z')];
  assert.deepEqual(agents(timed), [['Fix CI', 2, '2026-11-25T12:00:00Z'], ['worker w2', 1, '2026-11-25T11:00:00Z']]);
});

test('a message typed to an agent makes it the latest', () => {
  const told = { id: 6, kind: 'text', text: 'go on', reply_to: null, direction: 'in' as const, worker: 'Fix CI', created_at: '2026-11-25T13:00:00Z' };
  assert.deepEqual(agents([...rows, told]), [['Fix CI', 1, '2026-11-25T13:00:00Z'], ['worker w2', 1, '']]);
});

test('stores the filter per thread, All drops it, broken storage falls back', () => {
  const data = new Map<string, string>();
  (globalThis as any).localStorage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => data.set(k, v),
    removeItem: (k: string) => data.delete(k),
  };
  assert.deepEqual(loadFilter('m', 4), ALL);
  saveFilter('m', 4, { show: 'agent:Fix CI', mine: true, me: true });
  assert.deepEqual(loadFilter('m', 4), { show: 'agent:Fix CI', mine: true, me: true });
  data.set('rowfilter:m|6', '{"show":"work","mine":true}');
  assert.deepEqual(loadFilter('m', 6), { show: 'work', mine: true, me: false });
  data.delete('rowfilter:m|6');
  assert.deepEqual(loadFilter('m', 5), ALL);
  saveFilter('m', 4, ALL);
  assert.equal(data.size, 0);
  data.set('rowfilter:m|4', '{bad');
  assert.deepEqual(loadFilter('m', 4), ALL);
  delete (globalThis as any).localStorage;
  assert.deepEqual(loadFilter('m', 4), ALL);
  saveFilter('m', 4, ALL);
});

test('a message typed to an agent shows under that agent and in the work view', () => {
  const told = { id: 10, kind: 'text', text: 'use 2025', reply_to: null, direction: 'in' as const, worker: 'Fix CI' };
  const list = [...rows, told];
  const ids = (show: string, mine = false) => filterRows(list, { show, mine, me: false }).map(({ m }) => m.id);
  assert.deepEqual(ids('agent:Fix CI'), [4, 10]);
  assert.deepEqual(ids('agent:Fix CI', true), [1, 3, 4, 10]);
  assert.deepEqual(ids('work'), [4, 5, 10]);
  assert.deepEqual(ids('messages'), [1, 2, 3, 10]);
  assert.deepEqual(agents(list), [['Fix CI', 1, ''], ['worker w2', 1, '']]);
});

test('the selected agent and the running agent id it goes to', () => {
  assert.equal(selectedAgent({ show: 'agent:Fix CI', mine: true }), 'Fix CI');
  assert.equal(selectedAgent({ show: 'work', mine: true }), null);
  assert.equal(selectedAgent(ALL), null);
  const run = [
    { id: 'a1', description: 'Fix CI', finished: false },
    { id: 'a2', description: 'Old', finished: true },
  ];
  assert.equal(agentId('Fix CI', run), 'a1');
  assert.equal(agentId('Old', run), null);
  assert.equal(agentId('worker w2', run), null);
  assert.equal(agentId('Fix CI', undefined), null);
});

test('an ended agent is reopened by the id of its newest run with that name', () => {
  const done = [
    { id: 'a1', description: 'Fix CI', last_at: '2026-11-25T09:00:00Z' },
    { id: 'a2', description: 'Fix CI', last_at: '2026-11-25T10:00:00Z' },
    { id: 'a3', description: 'Other', last_at: null },
  ];
  assert.equal(endedAgentId('Fix CI', done), 'a2');
  assert.equal(endedAgentId('Other', done), 'a3');
  assert.equal(endedAgentId('Gone', done), null);
  assert.equal(endedAgentId('Fix CI', undefined), null);
});

test('clicking an agent picks it, clicking it again goes back to All, keeping the toggle', () => {
  assert.deepEqual(toggleAgent({ show: 'work', mine: true, me: false }, 'Fix CI'), { show: 'agent:Fix CI', mine: true, me: false });
  assert.deepEqual(toggleAgent({ show: 'agent:Fix CI', mine: true, me: false }, 'Fix CI'), { show: 'all', mine: true, me: false });
  assert.deepEqual(toggleAgent({ show: 'agent:Fix CI', mine: false, me: false }, 'Docs'), { show: 'agent:Docs', mine: false, me: false });
});

test('agent list collapsed state round-trips, broken storage reads as shown', () => {
  const data = new Map<string, string>();
  (globalThis as any).localStorage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => data.set(k, v),
    removeItem: (k: string) => data.delete(k),
  };
  assert.equal(loadAgentListHidden(), false);
  saveAgentListHidden(true);
  assert.equal(loadAgentListHidden(), true);
  saveAgentListHidden(false);
  assert.equal(data.size, 0);
  delete (globalThis as any).localStorage;
  assert.equal(loadAgentListHidden(), false);
  saveAgentListHidden(true);
});

test('with my messages: one agent also shows every message the user typed, not peers', () => {
  const other = { id: 6, kind: 'text', text: 'unrelated', reply_to: null, direction: 'in' as const };
  const told = { id: 7, kind: 'text', text: 'use 2025', reply_to: null, direction: 'in' as const, worker: 'Fix CI' };
  const viaPeer = { id: 8, kind: 'peer', text: 'from m2', reply_to: null, direction: 'in' as const };
  const list = [me, peer, reply, fix, old, other, told, viaPeer];
  const rows3 = (show: string, mine: boolean, me: boolean) => filterRows(list, { show, mine, me }).map(({ m, ctx }) => [m.id, ctx]);
  assert.deepEqual(rows3('agent:Fix CI', false, true), [[1, null], [4, null], [6, null], [7, null]]);
  assert.deepEqual(rows3('agent:Fix CI', true, true), [[1, 'request'], [3, 'reply'], [4, null], [6, null], [7, null]]);
  assert.deepEqual(rows3('agent:Fix CI', false, false), [[4, null], [7, null]]);
  assert.deepEqual(rows3('work', false, true), [[4, null], [5, null], [7, null]]);
  assert.equal(filterRows(list, { ...ALL, me: true }).length, list.length);
});

test('picking an agent or All keeps both toggles', () => {
  const f = { show: 'all', mine: true, me: true };
  assert.deepEqual(toggleAgent(f, 'Fix CI'), { show: 'agent:Fix CI', mine: true, me: true });
  assert.deepEqual(toggleAgent(toggleAgent(f, 'Fix CI'), 'Fix CI'), f);
});
