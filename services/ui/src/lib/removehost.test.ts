import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canRemove, dropHost, removeNote } from './removehost.ts';

test('offline host removes with one tap, online needs its name typed', () => {
  assert.equal(canRemove({ name: 'bmw', online: false }, ''), true);
  assert.equal(canRemove({ name: 'bmw', online: true }, ''), false);
  assert.equal(canRemove({ name: 'bmw', online: true }, 'bm'), false);
  assert.equal(canRemove({ name: 'bmw', online: true }, ' bmw '), true);
});

test('removeNote warns when online', () => {
  assert.match(removeNote({ name: 'bmw', online: true }), /^bmw is online/);
  assert.doesNotMatch(removeNote({ name: 'bmw', online: false }), /online/);
  assert.match(removeNote({ name: 'bmw', online: false }), /revokes its node token/);
});

test('dropHost removes it and moves off it when it was shown', () => {
  const hosts = [{ name: 'a' }, { name: 'b' }];
  assert.deepEqual(dropHost(hosts, 'a', 'a'), { hosts: [{ name: 'b' }], current: 'b' });
  assert.deepEqual(dropHost(hosts, 'a', 'b'), { hosts: [{ name: 'b' }], current: 'b' });
  assert.deepEqual(dropHost([{ name: 'a' }], 'a', 'a'), { hosts: [], current: null });
});
