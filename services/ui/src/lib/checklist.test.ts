import assert from 'node:assert/strict';
import { test } from 'node:test';
import { checklistOf, checkText, loadChecklistShown, saveChecklistShown } from './checklist.ts';
import type { ChecklistStatus } from './types.ts';

const item = (id: number, done: boolean, done_at: string | null = null, status: ChecklistStatus = done ? 'done' : 'open') => ({
  id,
  text: `item ${id}`,
  status,
  done,
  by: 'assistant' as const,
  message_id: null,
  created_at: '2026-11-05T10:00:00Z',
  done_at,
});

test('open items stay in order, done ones are left out', () => {
  const t = { checklist: [item(1, true, '2026-11-05T10:00:00Z'), item(2, false), item(3, true, '2026-11-05T11:00:00Z'), item(4, false)] };
  const list = checklistOf(t);
  assert.deepEqual(list.open.map((c) => c.id), [2, 4]);
  assert.deepEqual(Object.keys(list), ['open', 'working', 'dismissed']);
  assert.ok(Object.values(list).every((l) => l.every((c) => c.status !== 'done')));
  const empty = { open: [], working: [], dismissed: [] };
  assert.deepEqual(checklistOf(undefined), empty);
  assert.deepEqual(checklistOf({}), empty);
});

test('in progress and dismissed items have their own lists', () => {
  const t = { checklist: [item(1, false, null, 'working'), item(2, false), item(3, false, null, 'dismissed'), item(4, false, null, 'dismissed'), item(5, false, null, 'working')] };
  const { open, working, dismissed } = checklistOf(t);
  assert.deepEqual(open.map((c) => c.id), [2]);
  assert.deepEqual(working.map((c) => c.id), [1, 5]);
  assert.deepEqual(dismissed.map((c) => c.id), [4, 3]);
});

test('an item from an older hub (done only) still sorts', () => {
  const old = (id: number, done: boolean) => ({ id, text: 'x', done, by: 'user' as const, message_id: null, created_at: '', done_at: null });
  const list = checklistOf({ checklist: [old(1, true), old(2, false)] as never });
  assert.deepEqual(list.open.map((c) => c.id), [2]);
  assert.deepEqual([...list.working, ...list.dismissed], []);
});

test('item text is one trimmed line', () => {
  assert.equal(checkText('  Fix\n the   CI  '), 'Fix the CI');
  assert.equal(checkText(' \n '), '');
});

test('panel choice round-trips through localStorage, shown by default', () => {
  const mem = new Map<string, string>();
  const g = globalThis as { localStorage?: unknown };
  g.localStorage = {
    getItem: (k: string) => mem.get(k) ?? null,
    setItem: (k: string, v: string) => mem.set(k, v),
    removeItem: (k: string) => mem.delete(k),
  };
  assert.equal(loadChecklistShown(), true);
  saveChecklistShown(false);
  assert.equal(loadChecklistShown(), false);
  saveChecklistShown(true);
  assert.equal(loadChecklistShown(), true);
  assert.equal(mem.size, 0);
  delete g.localStorage;
  assert.equal(loadChecklistShown(), true);
});
