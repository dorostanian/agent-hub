import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buttons, cancel, initial, key, pickMime, press, started, verdict, type Key } from './recorder.ts';

test('press starts, double press while starting does not start twice, press again stops', () => {
  let [s, a] = press(initial);
  assert.equal(a, 'start');
  [s, a] = press(s); // second tap before the mic is ready cancels, no second start
  assert.equal(a, 'cancel');
  assert.equal(s.phase, 'idle');
  [s, a] = started(s, 100); // the late mic is released
  assert.equal(a, 'cancel');
  [s, a] = press(initial);
  [s, a] = started(s, 80);
  assert.equal(s.phase, 'recording');
  [s, a] = press(s);
  assert.equal(a, 'stop');
  assert.equal(s.phase, 'idle');
});

test('tap toggle only: a slow tap keeps recording, nothing stops it but the next press (no hold mode)', () => {
  let [s, a] = press(initial);
  [s, a] = started(s, 900); // mic took long (iOS permission sheet): still recording
  assert.deepEqual([s.phase, a], ['recording', null]);
  assert.equal(s.startedAt, 900);
  [s, a] = press(s);
  assert.deepEqual([s.phase, a], ['idle', 'stop']);
});

test('buttons: mic with attachments, Send for text, only the mic while recording', () => {
  assert.deepEqual(buttons('idle', false, false), { send: false, mic: true });
  assert.deepEqual(buttons('idle', true, false), { send: true, mic: false });
  assert.deepEqual(buttons('idle', false, true), { send: true, mic: true });
  assert.deepEqual(buttons('idle', true, true), { send: true, mic: true });
  assert.deepEqual(buttons('starting', true, true), { send: false, mic: true });
  assert.deepEqual(buttons('recording', false, false), { send: false, mic: true });
});

test('cancel resets from any phase; stray started() after cancel releases the mic', () => {
  let [s] = press(initial);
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

const k = (key: string, mods: Partial<Key> = {}): Key => ({ key, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, ...mods });

test('key: ⌘J or Ctrl+J starts, is swallowed but ignored once started, Shift is ignored', () => {
  let [s, a, swallow] = key(initial, k('j', { metaKey: true }), false);
  assert.deepEqual([s.phase, a, swallow], ['starting', 'start', true]);
  assert.equal(key(initial, k('J', { ctrlKey: true }), true)[1], 'start'); // from the composer textarea, caps lock
  [s, a, swallow] = key(s, k('j', { metaKey: true }), false); // second ⌘J while starting
  assert.deepEqual([s.phase, a, swallow], ['starting', null, true]);
  [s] = started(s, 100);
  [s, a, swallow] = key(s, k('j', { metaKey: true }), false); // and while recording
  assert.deepEqual([s.phase, a, swallow], ['recording', null, true]);
  assert.deepEqual(key(initial, k('j', { metaKey: true, shiftKey: true }), false), [initial, null, false]);
  assert.deepEqual(key(initial, k('j'), false), [initial, null, false]);
});

test('key: Enter stops and sends while recording, Escape cancels', () => {
  let [s] = key(initial, k('j', { metaKey: true }), false);
  [s] = started(s, 100);
  const [sent, a, swallow] = key(s, k('Enter'), false);
  assert.deepEqual([sent.phase, a, swallow], ['idle', 'stop', true]);
  const [gone, a2, sw2] = key(s, k('Escape'), false);
  assert.deepEqual([gone, a2, sw2], [initial, 'cancel', true]);
});

test('key: Enter while starting is swallowed, Escape while starting cancels', () => {
  const [s] = key(initial, k('j', { ctrlKey: true }), false);
  assert.deepEqual(key(s, k('Enter'), false), [s, null, true]);
  assert.deepEqual(key(s, k('Escape'), false), [initial, 'cancel', true]);
});

test('key: idle Enter/Escape, Shift+Enter, other fields and other keys pass through', () => {
  assert.deepEqual(key(initial, k('Enter'), true), [initial, null, false]); // text Enter-to-send untouched
  assert.deepEqual(key(initial, k('Escape'), false), [initial, null, false]);
  let [s] = key(initial, k('j', { metaKey: true }), false);
  [s] = started(s, 100);
  assert.deepEqual(key(s, k('Enter'), true), [s, null, false]); // palette search keeps its Enter
  assert.deepEqual(key(s, k('Escape'), true), [s, null, false]);
  assert.deepEqual(key(s, k('Enter', { shiftKey: true }), false), [s, null, false]);
  assert.deepEqual(key(s, k('k', { metaKey: true }), false), [s, null, false]);
});
