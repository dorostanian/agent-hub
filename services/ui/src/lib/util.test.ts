import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ago, awayFromBottom, fileSize, JUMP_PX, relTime, stamp, swipeOffset } from './util.ts';

test('swipeOffset follows the finger, ignores left swipes, resists past the max', () => {
  assert.equal(swipeOffset(-30), 0);
  assert.equal(swipeOffset(40), 40);
  assert.equal(swipeOffset(90), 90);
  assert.equal(swipeOffset(130), 100);
});

test('fileSize: bytes, whole KB, MB with one decimal below 10', () => {
  assert.equal(fileSize(820), '820 B');
  assert.equal(fileSize(14 * 1024 + 300), '14 KB');
  assert.equal(fileSize(2.44 * 1024 * 1024), '2.4 MB');
  assert.equal(fileSize(25 * 1024 * 1024), '25 MB');
});

test('awayFromBottom: only once scrolled up more than JUMP_PX from the end', () => {
  assert.equal(awayFromBottom(2000, 1400, 600), false); // at the bottom
  assert.equal(awayFromBottom(2000, 1400 - JUMP_PX, 600), false); // just at the threshold
  assert.equal(awayFromBottom(2000, 1400 - JUMP_PX - 1, 600), true);
  assert.equal(awayFromBottom(500, 0, 600), false); // shorter than the view
});

test('relTime: just now, min, hours, days, then a short date (year only if another year)', () => {
  const now = new Date(2026, 10, 4, 16, 30).getTime();
  const at = (y: number, mo: number, d: number, h: number, mi: number, sec = 0) => new Date(y, mo, d, h, mi, sec).toISOString();
  assert.equal(relTime(at(2026, 10, 4, 16, 29, 30), now), 'just now');
  assert.equal(relTime(at(2026, 10, 4, 16, 31), now), 'just now'); // clock skew: never negative
  assert.equal(relTime(at(2026, 10, 4, 16, 29), now), '1 min ago');
  assert.equal(relTime(at(2026, 10, 4, 16, 5), now), '25 min ago');
  assert.equal(relTime(at(2026, 10, 4, 15, 30), now), '1 hour ago');
  assert.equal(relTime(at(2026, 10, 4, 9, 0), now), '7 hours ago');
  assert.equal(relTime(at(2026, 10, 3, 16, 0), now), '1 day ago');
  assert.equal(relTime(at(2026, 9, 30, 12, 0), now), '5 days ago');
  assert.equal(relTime(at(2026, 9, 20, 21, 4), now), '20 Oct');
  assert.equal(relTime(at(2025, 11, 3, 21, 4), now), '3 Dec 2025');
});

test('ago: now, m, h, d, then a short date (year only if another year)', () => {
  const now = new Date(2026, 10, 4, 16, 30).getTime();
  const at = (y: number, mo: number, d: number, h: number, mi: number, sec = 0) => new Date(y, mo, d, h, mi, sec).toISOString();
  assert.equal(ago(at(2026, 10, 4, 16, 29, 30), now), 'now');
  assert.equal(ago(at(2026, 10, 4, 16, 31), now), 'now'); // clock skew: never negative
  assert.equal(ago(at(2026, 10, 4, 16, 27), now), '3m');
  assert.equal(ago(at(2026, 10, 4, 14, 0), now), '2h');
  assert.equal(ago(at(2026, 10, 1, 16, 0), now), '3d');
  assert.equal(ago(at(2026, 9, 20, 21, 4), now), '20 Oct');
  assert.equal(ago(at(2025, 11, 3, 21, 4), now), '3 Dec 2025');
});

test('stamp: time today, weekday and time this week, then a short date', () => {
  const now = new Date(2026, 10, 25, 16, 30).getTime(); // Wed 25 Nov
  const at = (y: number, mo: number, d: number, h: number, mi: number) => new Date(y, mo, d, h, mi).toISOString();
  assert.equal(stamp(at(2026, 10, 25, 14, 32), now), '14:32');
  assert.equal(stamp(at(2026, 10, 25, 0, 5), now), '00:05');
  assert.equal(stamp(at(2026, 10, 24, 23, 59), now), 'Tue 23:59');
  assert.equal(stamp(at(2026, 10, 19, 9, 0), now), 'Thu 09:00');
  assert.equal(stamp(at(2026, 10, 18, 23, 0), now), '18 Nov');
  assert.equal(stamp(at(2025, 11, 3, 21, 4), now), '3 Dec 2025');
  assert.equal(stamp('', now), '');
});
