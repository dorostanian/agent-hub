import assert from 'node:assert/strict';
import { test } from 'node:test';
import { accountTitle, bottleneck, dayLabel, dayPct, dayRow, dayTitle, resetLabel, timeLeft, usageLine, usageRows, usageStale, usageTitle, usageTone } from './usage.ts';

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

test('time left: days from a day up, hours under a day, minutes under an hour', () => {
  const at = (ms: number) => (now + ms) / 1000;
  const h = 3_600_000;
  assert.equal(timeLeft(at(4 * 24 * h + 17 * h), now), '4.7d');
  assert.equal(timeLeft(at(3 * 24 * h), now), '3d');
  assert.equal(timeLeft(at(24 * h), now), '1d');
  assert.equal(timeLeft(at(23.6 * h), now), '1d');
  assert.equal(timeLeft(at(23 * h), now), '23h');
  assert.equal(timeLeft(at(2.3 * h), now), '2h');
  assert.equal(timeLeft(at(40 * 60_000), now), '40m');
  assert.equal(timeLeft(at(10_000), now), '1m');
  assert.equal(timeLeft(at(-5_000), now), '1m');
});

test('rows: % left rounded, 5-hour first, passed windows dropped', () => {
  const rows = usageRows(u, now);
  assert.deepEqual(rows.map((r) => [r.key, r.left, r.resets]), [['5h', 62, '18:00'], ['week', 80, 'Tue 09:05']]);
  assert.deepEqual(rows.map((r) => r.timeLeft), ['2h', '3.7d']);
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

test('day row: % of the day budget left, its share of the week, where the count started', () => {
  // 80% left over 4.4 days = 18.3% of the week a day; 7 of it used, 11.3 left
  const day = { budget: 18.3, used: 7, left: 11.3, start_used: 20, start_at: sec(2026, 9, 30, 0, 0) - 120 };
  const d = dayRow({ ...u, day }, now)!;
  assert.deepEqual(d, { pct: 62, share: '11', budget: '18', week: 80, from: 'start of day', estimated: false });
  assert.equal(dayLabel(d), 'today 62% left (≈11% of week)');
  // under 10% of the week: one decimal; first reading of the day: its time
  const small = dayRow({ ...u, day: { budget: 5, used: 1.9, left: 3.1, start_used: 20, start_at: sec(2026, 9, 30, 8, 3) } }, now)!;
  assert.deepEqual([small.pct, small.share, small.budget, small.from], [62, '3.1', '5', '08:03']);
  assert.equal(dayTitle(small), 'Today: 62% left (≈3.1% of week)\nDay budget 5% of week, counted from 08:03\nWeekly: 80% left');
  // spent: 0, never negative; a zero budget (week used up) is 0 too; never above 100
  assert.equal(dayRow({ ...u, day: { ...day, left: 0 } }, now)?.pct, 0);
  assert.equal(dayRow({ ...u, day: { ...day, budget: 0, left: 0 } }, now)?.pct, 0);
  assert.equal(dayRow({ ...u, day: { ...day, left: 25 } }, now)?.pct, 100);
  // none without the numbers, or once the weekly window is over
  assert.equal(dayRow(u, now), null);
  assert.equal(dayRow({ ...u, day: null }, now), null);
  assert.equal(dayRow(null, now), null);
  assert.equal(dayRow({ ...u, day, seven_day: { used_percentage: 20, resets_at: now / 1000 - 1 } }, now), null);
});

test('estimated start of day: ~ before the %, tooltip says it is a guess until a reading before midnight', () => {
  const day = { budget: 5, used: 1.9, left: 3.1, start_used: 20, start_at: sec(2026, 9, 30, 8, 3), estimated: true };
  const d = dayRow({ ...u, day }, now)!;
  assert.equal(d.estimated, true);
  assert.equal(dayPct(d), '~62%');
  assert.equal(dayLabel(d), 'today ~62% left (≈3.1% of week)');
  assert.equal(
    dayTitle(d),
    'Today: ~62% left (≈3.1% of week)\nDay budget 5% of week, start of day estimated (first reading 08:03)\nWeekly: 80% left',
  );
  // a payload from an older node has no flag: exact
  assert.equal(dayPct(dayRow({ ...u, day: { ...day, estimated: undefined } }, now)!), '62%');
});

test('day shows in the status line and the tooltip, the old text is unchanged without it', () => {
  const day = { budget: 5, used: 1.9, left: 3.1, start_used: 20, start_at: sec(2026, 9, 30, 8, 3) };
  const withDay = { ...u, day };
  const rows = usageRows(withDay, now);
  assert.equal(
    usageLine(rows, dayRow(withDay, now)),
    '5h 62% left, resets 18:00 · week 80% left, resets Tue 09:05 · today 62% left (≈3.1% of week)',
  );
  assert.equal(
    usageTitle(withDay, rows, now),
    'Plan usage\n5-hour: 62% left, resets 18:00\nWeekly: 80% left, resets Tue 09:05\nToday: 62% left (≈3.1% of week)\nDay budget 5% of week, counted from 08:03\nseen 15:41',
  );
  assert.equal(usageLine(rows), '5h 62% left, resets 18:00 · week 80% left, resets Tue 09:05');
});

test('account pill title: A, or B with the time A is back', () => {
  assert.equal(accountTitle({ active: 'A', a_resets: null }, now), 'Account A in use (backup account B ready)');
  const b = { active: 'B' as const, a_resets: sec(2026, 9, 30, 18, 0) };
  assert.equal(accountTitle(b, now), 'Backup account B in use: A hit its usage limit, back to A at 18:00');
  assert.equal(accountTitle({ ...b, a_resets: sec(2026, 9, 30, 15, 0) }, now), 'Backup account B in use: A hit its usage limit');
  assert.equal(accountTitle({ ...b, a_resets: null }, now), 'Backup account B in use: A hit its usage limit');
});
