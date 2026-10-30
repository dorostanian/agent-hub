import assert from 'node:assert/strict';
import { test } from 'node:test';
import { HISTORY_MAX, emptyNav, historyKey, step, visit, type Place } from './history.ts';

const mac: Place = { host: 'mac', view: 'all' };
const tax: Place = { host: 'mac', view: 3 };
const bmw: Place = { host: 'bmw', view: 'unsorted' };

test('visit pushes new places and skips the current one again', () => {
  let nav = visit(visit(emptyNav(), mac), tax);
  assert.deepEqual(nav, { stack: [mac, tax], at: 1 });
  assert.equal(visit(nav, { host: 'mac', view: 3 }), nav);
  nav = visit(nav, mac);
  assert.deepEqual(nav.stack, [mac, tax, mac]);
});

test('back and forward move without pushing; a new place after going back drops the forward ones', () => {
  let nav = visit(visit(visit(emptyNav(), mac), tax), bmw);
  nav = step(nav, -1)!;
  assert.deepEqual(nav.stack[nav.at], tax);
  nav = step(nav, -1)!;
  assert.deepEqual(nav.stack[nav.at], mac);
  assert.equal(step(nav, -1), null);
  nav = step(nav, 1)!;
  assert.deepEqual(nav.stack[nav.at], tax);
  assert.equal(nav.stack.length, 3);
  nav = visit(nav, { host: 'bmw', view: 'all' });
  assert.deepEqual(nav, { stack: [mac, tax, { host: 'bmw', view: 'all' }], at: 2 });
  assert.equal(step(nav, 1), null);
});

test('step passes over gone places; nothing left is null', () => {
  const nav = visit(visit(visit(emptyNav(), mac), tax), bmw);
  const noTax = (p: Place) => p.view !== 3;
  assert.deepEqual(step(nav, -1, noTax)?.at, 0);
  assert.equal(step(nav, -1, () => false), null);
  assert.equal(step(emptyNav(), 1), null);
});

test('history keeps the latest HISTORY_MAX places', () => {
  let nav = emptyNav();
  for (let i = 0; i < HISTORY_MAX + 5; i++) nav = visit(nav, { host: 'mac', view: i + 1 });
  assert.equal(nav.stack.length, HISTORY_MAX);
  assert.equal(nav.at, HISTORY_MAX - 1);
  assert.deepEqual(nav.stack[0], { host: 'mac', view: 6 });
});

test('historyKey: Cmd or Ctrl + [ is back, + ] is forward, also by physical key', () => {
  const key = (over: Partial<KeyboardEvent>) => ({ key: '', code: '', metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, ...over });
  assert.equal(historyKey(key({ metaKey: true, key: '[' })), -1);
  assert.equal(historyKey(key({ ctrlKey: true, key: ']' })), 1);
  assert.equal(historyKey(key({ metaKey: true, key: 'ü', code: 'BracketLeft' })), -1);
  assert.equal(historyKey(key({ key: '[' })), 0);
  assert.equal(historyKey(key({ metaKey: true, shiftKey: true, key: '{', code: 'BracketLeft' })), 0);
  assert.equal(historyKey(key({ metaKey: true, key: 'k' })), 0);
});
