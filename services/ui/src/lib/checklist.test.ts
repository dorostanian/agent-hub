import assert from 'node:assert/strict';
import { test } from 'node:test';
import { checklistOf, checkText, loadChecklistShown, saveChecklistShown } from './checklist.ts';

const item = (id: number, done: boolean, done_at: string | null = null) => ({
  id,
  text: `item ${id}`,
  done,
  by: 'assistant' as const,
  message_id: null,
  created_at: '2026-11-05T10:00:00Z',
  done_at,
});

test('open items stay in order, done ones latest first', () => {
  const t = { checklist: [item(1, true, '2026-11-05T10:00:00Z'), item(2, false), item(3, true, '2026-11-05T11:00:00Z'), item(4, false)] };
  const { open, done } = checklistOf(t);
  assert.deepEqual(open.map((c) => c.id), [2, 4]);
  assert.deepEqual(done.map((c) => c.id), [3, 1]);
  assert.deepEqual(checklistOf(undefined), { open: [], done: [] });
  assert.deepEqual(checklistOf({}), { open: [], done: [] });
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
