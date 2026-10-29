import assert from 'node:assert/strict';
import { test } from 'node:test';
import { swipeOffset } from './util.ts';

test('swipeOffset follows the finger, ignores left swipes, resists past the max', () => {
  assert.equal(swipeOffset(-30), 0);
  assert.equal(swipeOffset(40), 40);
  assert.equal(swipeOffset(90), 90);
  assert.equal(swipeOffset(130), 100);
});
