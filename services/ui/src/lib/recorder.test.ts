import assert from 'node:assert/strict';
import { test } from 'node:test';
import { cancel, initial, pickMime, press, release, started, verdict } from './recorder.ts';

test('mouse: press starts, double press while starting does not start twice, press again stops', () => {
  let [s, a] = press(initial, false, 0);
  assert.equal(a, 'start');
  [s, a] = press(s, false, 50); // second click before the mic is ready cancels, no second start
  assert.equal(a, 'cancel');
  assert.equal(s.phase, 'idle');
  [s, a] = started(s, 100); // the late mic is released
  assert.equal(a, 'cancel');
  [s, a] = press(initial, false, 0);
  [s, a] = started(s, 80);
  assert.equal(s.phase, 'recording');
  [s, a] = press(s, false, 3000);
  assert.equal(a, 'stop');
  assert.equal(s.phase, 'idle');
});

test('touch hold: release after holding sends', () => {
  let [s] = press(initial, true, 0);
  [s] = started(s, 200);
  const [s2, a] = release(s, 2000);
  assert.equal(a, 'stop');
  assert.equal(s2.phase, 'idle');
});

test('touch tap: quick tap keeps recording, a second tap stops', () => {
  let [s, a] = press(initial, true, 0);
  [s, a] = release(s, 120); // released before getUserMedia resolved
  assert.equal(a, null);
  assert.equal(s.mode, 'tap');
  [s, a] = started(s, 400);
  assert.equal(s.phase, 'recording');
  [s, a] = release(s, 500); // later releases are ignored in tap mode
  assert.equal(a, null);
  [s, a] = press(s, true, 4000);
  assert.equal(a, 'stop');
});

test('touch hold released while the mic is still starting: cancel once started', () => {
  let [s, a] = press(initial, true, 0);
  [s, a] = release(s, 900);
  assert.equal(a, null);
  [s, a] = started(s, 1200);
  assert.equal(a, 'cancel');
  assert.equal(s.phase, 'idle');
});

test('cancel resets from any phase; stray started() after cancel releases the mic', () => {
  let [s] = press(initial, true, 0);
  let a;
  [s, a] = cancel(s);
  assert.equal(a, 'cancel');
  assert.equal(s.phase, 'idle');
  [s, a] = started(s, 10);
  assert.equal(a, 'cancel');
  assert.deepEqual(cancel(initial), [initial, null]);
});

test('verdict rejects short, empty and cancelled recordings', () => {
  assert.equal(verdict(300, 1000, false), 'too-short');
  assert.equal(verdict(2000, 0, false), 'empty');
  assert.equal(verdict(2000, 1000, true), 'cancelled');
  assert.equal(verdict(2000, 1000, false), 'send');
});

test('pickMime: mp4 on Safari, webm on Chrome', () => {
  const all = () => true;
  const ios = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';
  const chrome = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36';
  assert.equal(pickMime(ios, all), 'audio/mp4');
  assert.equal(pickMime(chrome, all), 'audio/webm;codecs=opus');
  assert.equal(pickMime(ios, (t) => t === 'audio/webm'), 'audio/webm');
  assert.equal(pickMime(chrome, () => false), undefined);
});
