import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileSize, swipeOffset } from './util.ts';

test('swipeOffset follows the finger, ignores left swipes, resists past the max', () => {
  assert.equal(swipeOffset(-30), 0);
  assert.equal(swipeOffset(40), 40);
  assert.equal(swipeOffset(90), 90);
  assert.equal(swipeOffset(130), 100);
});

test('fileSize: bytes, whole KB, MB with one decimal below 10', () => {
  assert.equal(fileSize(820), '820 B');
  assert.equal(fileSize(14 * 1024 + 300), '14 KB');
  assert.equal(fileSize(2.44 * 1024 * 1024), '2.4 MB');
  assert.equal(fileSize(25 * 1024 * 1024), '25 MB');
});
