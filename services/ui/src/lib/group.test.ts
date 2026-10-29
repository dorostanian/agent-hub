import assert from 'node:assert/strict';
import { test } from 'node:test';
import { groupRuns, runLabel, splitFinished } from './group.ts';
import type { Agent } from './types.ts';

const agent = (id: string, description: string, last_at: string, kind: Agent['kind'] = 'work'): Agent => ({
  id, type: 'general-purpose', description, depth: 1, shape: null, finished: true,
  started_at: last_at, last_at, last_activity: '', kind, tail: [],
});

test('runLabel strips schedule words and normalizes spacing', () => {
  assert.equal(runLabel('Hourly mail-watch + bunq check'), 'Mail-watch + bunq check');
  assert.equal(runLabel('  Mail-watch   + bunq check '), 'Mail-watch + bunq check');
  assert.equal(runLabel('Hourly'), 'Hourly');
  assert.equal(runLabel('[scheduled] mail-watch + bunq check'), 'Mail-watch + bunq check');
});

test('groupRuns folds repeated runs, newest first', () => {
  const g = groupRuns([
    agent('a', 'Mail-watch + bunq check', '2026-10-29T06:00:00Z', 'scheduled'),
    agent('b', 'Hourly mail-watch + bunq check', '2026-10-29T07:55:00Z', 'scheduled'),
    agent('c', 'hourly MAIL-WATCH + bunq check', '2026-10-29T07:00:00Z', 'scheduled'),
    agent('d', 'Morning brief', '2026-10-29T05:00:00Z', 'scheduled'),
  ]);
  assert.deepEqual(g.map((x) => [x.label, x.count, x.latest.id]), [
    ['Mail-watch + bunq check', 3, 'b'],
    ['Morning brief', 1, 'd'],
  ]);
});

test('splitFinished keeps 3 recent work groups as chips, rest in dropdown, ignores scheduled', () => {
  const now = Date.parse('2026-10-29T08:00:00Z');
  const { recent, rest, restCount } = splitFinished(
    [
      agent('s', 'Mail-watch', '2026-10-29T07:59:00Z', 'scheduled'),
      agent('1', 'Build UI', '2026-10-29T07:50:00Z'),
      agent('2', 'Build UI', '2026-10-29T07:40:00Z'),
      agent('3', 'Fix api', '2026-10-29T07:30:00Z'),
      agent('4', 'Write docs', '2026-10-29T07:20:00Z'),
      agent('5', 'Review PR', '2026-10-29T07:10:00Z'),
      agent('6', 'Old task', '2026-10-29T04:00:00Z'),
    ],
    now,
  );
  assert.deepEqual(recent.map((g) => [g.label, g.count]), [['Build UI', 2], ['Fix api', 1], ['Write docs', 1]]);
  assert.deepEqual(rest.map((g) => g.label), ['Review PR', 'Old task']);
  assert.equal(restCount, 2);
});
