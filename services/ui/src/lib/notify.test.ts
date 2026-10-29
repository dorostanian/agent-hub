import assert from 'node:assert/strict';
import { test } from 'node:test';
import { shouldToast, withMute } from './notify.ts';

const base = { direction: 'out' as const, host: 'mondrio', current: 'personal', fresh: true, visible: true };

test('toast only for live replies from other assistants while the app is visible', () => {
  assert.equal(shouldToast(base), true);
  assert.equal(shouldToast({ ...base, current: 'mondrio' }), false); // open chat shows it already
  assert.equal(shouldToast({ ...base, direction: 'in' }), false);
  assert.equal(shouldToast({ ...base, kind: 'peer' }), false); // assistant-to-assistant
  assert.equal(shouldToast({ ...base, fresh: false }), false);
  assert.equal(shouldToast({ ...base, visible: false }), false); // OS push covers the background
  assert.equal(shouldToast({ ...base, muted: true }), false); // silenced on this device
});

test('withMute adds and removes a host, sorted and without duplicates', () => {
  assert.deepEqual(withMute([], 'work', true), ['work']);
  assert.deepEqual(withMute(['work'], 'home', true), ['home', 'work']);
  assert.deepEqual(withMute(['home', 'work'], 'work', true), ['home', 'work']);
  assert.deepEqual(withMute(['home', 'work'], 'home', false), ['work']);
  assert.deepEqual(withMute(['work'], 'home', false), ['work']);
});
