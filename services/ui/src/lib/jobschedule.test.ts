import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fromPreset, presetOf, problem, summary, tidy, type Schedule } from './jobschedule.ts';

test('summary reads like a sentence', () => {
  assert.equal(summary({ off: true }), 'off');
  assert.equal(summary({ every: 120, from: '08:00', to: '22:00' }), 'every 2 h, 08:00-22:00');
  assert.equal(summary({ every: 30, from: '00:00', to: '23:59' }), 'every 30 min');
  assert.equal(summary({ every: 60, from: '00:00', to: '23:59' }), 'every hour');
  assert.equal(summary({ every: 60, from: '00:30', to: '23:59' }), 'every hour at :30');
  assert.equal(summary({ every: 15, from: '09:00', to: '17:00', days: [1, 2, 3, 4, 5] }), 'every 15 min, 09:00-17:00, weekdays');
  assert.equal(summary({ at: ['14:00', '08:00'] }), 'daily at 08:00, 14:00');
  assert.equal(summary({ at: ['08:00'], days: [1, 2, 3, 4, 5] }), 'weekdays at 08:00');
  assert.equal(summary({ at: ['10:00'], days: [0, 6] }), 'weekends at 10:00');
  assert.equal(summary({ at: ['10:00'], days: [0, 3, 1] }), 'Mon, Wed, Sun at 10:00');
  assert.equal(summary({ at: ['10:00'], days: [0, 1, 2, 3, 4, 5, 6] }), 'daily at 10:00');
});

test('presets map to schedules and back, keeping days and the window', () => {
  assert.deepEqual(fromPreset('30'), { every: 30, from: '00:00', to: '23:59' });
  assert.deepEqual(fromPreset('off'), { off: true });
  assert.deepEqual(fromPreset('daily'), { at: ['08:00'] });
  const work: Schedule = { every: 60, from: '08:00', to: '18:00', days: [1, 2, 3, 4, 5] };
  assert.deepEqual(fromPreset('180', work), { every: 180, from: '08:00', to: '18:00', days: [1, 2, 3, 4, 5] });
  assert.deepEqual(fromPreset('daily', work), { at: ['08:00'], days: [1, 2, 3, 4, 5] });
  assert.deepEqual(fromPreset('custom', { off: true }), { every: 90, from: '00:00', to: '23:59' });
  assert.deepEqual(fromPreset('custom', { every: 45, from: '00:00', to: '23:59' }), { every: 45, from: '00:00', to: '23:59' });
  assert.equal(presetOf({ every: 15, from: '00:00', to: '23:59' }), '15');
  assert.equal(presetOf({ every: 45, from: '00:00', to: '23:59' }), 'custom');
  assert.equal(presetOf({ at: ['08:00'] }), 'daily');
  assert.equal(presetOf({ off: true }), 'off');
});

test('problem names what the hub would refuse', () => {
  assert.equal(problem({ off: true }), null);
  assert.equal(problem({ every: 30, from: '08:00', to: '22:00' }), null);
  assert.match(problem({ every: 5, from: '00:00', to: '23:59' }) ?? '', /15 to 720/);
  assert.match(problem({ every: 30, from: '22:00', to: '08:00' }) ?? '', /end must be after/);
  assert.match(problem({ every: 30, from: '', to: '08:00' }) ?? '', /start and an end/);
  assert.equal(problem({ at: [] }), 'Add a time');
  assert.match(problem({ at: [''] }) ?? '', /time/);
  assert.equal(problem({ at: ['08:00'], days: [] }), 'Pick at least one day');
});

test('tidy matches what the hub stores', () => {
  assert.deepEqual(tidy({ at: ['14:00', '08:00', '08:00'], days: [5, 1, 1] }), { at: ['08:00', '14:00'], days: [1, 5] });
  assert.deepEqual(tidy({ at: ['08:00'], days: [0, 1, 2, 3, 4, 5, 6] }), { at: ['08:00'] });
  assert.deepEqual(tidy({ every: 60, from: '08:00', to: '18:00' }), { every: 60, from: '08:00', to: '18:00' });
});
