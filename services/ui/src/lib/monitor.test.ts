import assert from 'node:assert/strict';
import { test } from 'node:test';
import { compactLevel, costLevel, hostLevel, isOld, spawnLevel, toolsLevel, type UsageStats } from './monitor.ts';

const base: UsageStats = {
  cost_day: 10,
  cost_median: 10,
  compactions_day: 1,
  spawns_hour: 2,
  spawns_hour_max: 4,
  tools_per_turn_p90: 1,
  turns: 30,
  turns_over_6: 0,
  at: '2026-11-17T22:00:00',
};

test('cost alerts only over 2x median and from $20', () => {
  assert.equal(costLevel({ ...base, cost_day: 19, cost_median: 5 }), 'ok');
  assert.equal(costLevel({ ...base, cost_day: 25, cost_median: 10 }), 'bad');
  assert.equal(costLevel({ ...base, cost_day: 25, cost_median: 15 }), 'warn');
  assert.equal(costLevel({ ...base, cost_day: 25, cost_median: 20 }), 'ok');
  assert.equal(costLevel({ ...base, cost_day: 50, cost_median: 0 }), 'ok');
});

test('compactions and spawns: at the limit warn, over it bad', () => {
  assert.equal(compactLevel({ ...base, compactions_day: 5 }), 'warn');
  assert.equal(compactLevel({ ...base, compactions_day: 6 }), 'bad');
  assert.equal(compactLevel({ ...base, compactions_day: null }), 'ok');
  assert.equal(spawnLevel(14), 'ok');
  assert.equal(spawnLevel(15), 'warn');
  assert.equal(spawnLevel(16), 'bad');
  assert.equal(toolsLevel({ ...base, tools_per_turn_p90: 3 }), 'warn');
});

test('host level is the worst value', () => {
  assert.equal(hostLevel(base), 'ok');
  assert.equal(hostLevel({ ...base, tools_per_turn_p90: 4 }), 'warn');
  assert.equal(hostLevel({ ...base, spawns_hour_max: 20 }), 'bad');
});

test('stats older than 30 min are old', () => {
  const at = new Date(base.at).getTime();
  assert.ok(!isOld(base, at + 29 * 60_000));
  assert.ok(isOld(base, at + 31 * 60_000));
});
