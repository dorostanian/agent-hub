import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bootDone, hideBoot } from './boot.ts';

test('bootDone waits for the auth check and, when open, the first data', () => {
  assert.equal(bootDone('checking', false), false);
  assert.equal(bootDone('checking', true), false);
  assert.equal(bootDone('open', false), false);
  assert.equal(bootDone('open', true), true);
  for (const s of ['locked', 'setup', 'approval', 'offline']) assert.equal(bootDone(s, false), true);
});

test('hideBoot removes the spinner once', () => {
  let removed = 0;
  const el = { remove: () => removed++ };
  let present = true;
  const doc = { getElementById: (id: string) => (id === 'boot' && present ? ((present = false), el) : null) };
  hideBoot(doc as unknown as Document);
  hideBoot(doc as unknown as Document);
  assert.equal(removed, 1);
});
