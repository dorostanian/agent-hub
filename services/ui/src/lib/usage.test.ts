import assert from 'node:assert/strict';
import { test } from 'node:test';
import { accountTitle, bottleneck, resetLabel, usageLine, usageRows, usageStale, usageTitle, usageTone } from './usage.ts';

// local times, so the labels do not depend on the machine's time zone
const now = new Date(2026, 9, 30, 15, 42).getTime(); // Fri 30 Oct
const sec = (...a: [number, number, number, number, number]) => new Date(...a).getTime() / 1000;
const u = {
  five_hour: { used_percentage: 38.4, resets_at: sec(2026, 9, 30, 18, 0) },
  seven_day: { used_percentage: 20, resets_at: sec(2026, 10, 3, 9, 5) },
  at: now / 1000 - 60,
};

test('reset label: time today, weekday otherwise', () => {
  assert.equal(resetLabel(sec(2026, 9, 30, 18, 0), now), '18:00');
  assert.equal(resetLabel(sec(2026, 9, 31, 1, 30), now), 'Sat 01:30');
});

test('rows: % left rounded, 5-hour first, passed windows dropped', () => {
  const rows = usageRows(u, now);
  assert.deepEqual(rows.map((r) => [r.key, r.left, r.resets]), [['5h', 62, '18:00'], ['week', 80, 'Tue 09:05']]);
  assert.equal(usageLine(rows), '5h 62% left, resets 18:00 · week 80% left, resets Tue 09:05');
  const passed = { ...u, five_hour: { used_percentage: 99, resets_at: now / 1000 - 1 } };
  assert.deepEqual(usageRows(passed, now).map((r) => r.key), ['week']);
  assert.deepEqual(usageRows({ at: u.at }, now), []);
  assert.deepEqual(usageRows(null, now), []);
  assert.equal(usageRows({ ...u, five_hour: { used_percentage: 100.4, resets_at: u.five_hour.resets_at } }, now)[0].left, 0);
});

test('bottleneck: least left wins, the later reset on a tie', () => {
  assert.equal(bottleneck(usageRows(u, now))?.key, '5h');
  const tight = { ...u, seven_day: { ...u.seven_day, used_percentage: 85 } };
  assert.equal(bottleneck(usageRows(tight, now))?.key, 'week');
  const tie = { ...u, five_hour: { ...u.five_hour, used_percentage: 85.2 }, seven_day: { ...u.seven_day, used_percentage: 84.8 } };
  assert.equal(bottleneck(usageRows(tie, now))?.key, 'week');
  assert.equal(bottleneck([]), undefined);
});

test('usage tone: muted, amber at 20% left or less, red at 5% or less, faded when stale', () => {
  assert.equal(usageTone(62, false), 'text-mute');
  assert.equal(usageTone(21, false), 'text-mute');
  assert.equal(usageTone(20, false), 'text-busy');
  assert.equal(usageTone(6, false), 'text-busy');
  assert.equal(usageTone(5, false), 'text-danger');
  assert.equal(usageTone(0, false), 'text-danger');
  assert.equal(usageTone(3, true), 'text-mute/60');
});

test('stale after 15 minutes, tooltip with both windows', () => {
  assert.equal(usageStale(u, now), false);
  const old = { ...u, at: now / 1000 - 16 * 60 };
  assert.equal(usageStale(old, now), true);
  assert.equal(
    usageTitle(u, usageRows(u, now), now),
    'Plan usage\n5-hour: 62% left, resets 18:00\nWeekly: 80% left, resets Tue 09:05\nseen 15:41',
  );
  assert.match(usageTitle(old, usageRows(old, now), now), /\nstale, last seen 15:26$/);
});

test('account pill title: A, or B with the time A is back', () => {
  assert.equal(accountTitle({ active: 'A', a_resets: null }, now), 'Account A in use (backup account B ready)');
  const b = { active: 'B' as const, a_resets: sec(2026, 9, 30, 18, 0) };
  assert.equal(accountTitle(b, now), 'Backup account B in use: A hit its usage limit, back to A at 18:00');
  assert.equal(accountTitle({ ...b, a_resets: sec(2026, 9, 30, 15, 0) }, now), 'Backup account B in use: A hit its usage limit');
  assert.equal(accountTitle({ ...b, a_resets: null }, now), 'Backup account B in use: A hit its usage limit');
});
