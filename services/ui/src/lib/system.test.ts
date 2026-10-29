import assert from 'node:assert/strict';
import { test } from 'node:test';
import { batteryTone, isStale, systemTitle, tone } from './system.ts';

const now = Date.parse('2026-10-29T12:00:00Z');
const s = { cpu: 12.4, mem: 71, load: [1.2, 1.1, 0.9], cores: 10, mem_used_gb: 11.4, mem_total_gb: 16, at: '2026-10-29T11:59:30Z' };

test('tone: green, amber, red, grey when stale', () => {
  assert.equal(tone(69.9, false), 'text-idle');
  assert.equal(tone(70, false), 'text-busy');
  assert.equal(tone(90, false), 'text-danger');
  assert.equal(tone(95, true), 'text-mute/60');
});

test('stale after 2 minutes, tooltip details', () => {
  assert.equal(isStale(s, now), false);
  assert.equal(isStale({ ...s, at: '2026-10-29T11:57:59Z' }, now), true);
  assert.equal(systemTitle(s, now), 'CPU 12%, load 1.20 1.10 0.90 (10 cores)\nMemory 71%: 11.4 of 16 GB\n30 s ago');
  assert.match(systemTitle({ ...s, at: '2026-10-29T11:50:00Z' }, now), /stale, last 10 min ago/);
});

test('battery: tone by charge when unplugged, tooltip with time left', () => {
  assert.equal(batteryTone({ percent: 15, plugged: false, secs_left: null }, false), 'text-danger');
  assert.equal(batteryTone({ percent: 30, plugged: false, secs_left: null }, false), 'text-busy');
  assert.equal(batteryTone({ percent: 31, plugged: false, secs_left: null }, false), 'text-idle');
  assert.equal(batteryTone({ percent: 10, plugged: true, secs_left: null }, false), 'text-idle');
  assert.equal(batteryTone({ percent: 10, plugged: false, secs_left: null }, true), 'text-mute/60');
  const on = { ...s, battery: { percent: 42, plugged: false, secs_left: 5400 } };
  assert.match(systemTitle(on, now), /\nBattery 42% on battery, 1h 30m left\n/);
  const charging = { ...s, battery: { percent: 80, plugged: true, secs_left: null } };
  assert.match(systemTitle(charging, now), /\nBattery 80% plugged in\n/);
  assert.doesNotMatch(systemTitle(s, now), /Battery/);
});
