import assert from 'node:assert/strict';
import { test } from 'node:test';
import { blocksScroll, lockDirection, settleOpen, startsAtEdge, visibleWidth } from './drawer.ts';

test('direction lock waits for movement and prefers vertical when unclear', () => {
  assert.equal(lockDirection(4, 3), null);
  assert.equal(lockDirection(30, 5), 'h');
  assert.equal(lockDirection(-30, 5), 'h');
  assert.equal(lockDirection(12, 20), 'v');
  assert.equal(lockDirection(20, 18), 'v');
});

test('open gesture only from the left edge on mobile widths', () => {
  assert.equal(startsAtEdge(10, 390), true);
  assert.equal(startsAtEdge(24, 390), true);
  assert.equal(startsAtEdge(40, 390), false);
  assert.equal(startsAtEdge(5, 1280), false);
});

test('visible width follows the finger and is clamped', () => {
  assert.equal(visibleWidth('open', 120, 300), 120);
  assert.equal(visibleWidth('open', -20, 300), 0);
  assert.equal(visibleWidth('open', 500, 300), 300);
  assert.equal(visibleWidth('close', -100, 300), 200);
  assert.equal(visibleWidth('close', 50, 300), 300);
});

test('settle: distance threshold 35%, fast flings override', () => {
  assert.equal(settleOpen('open', 90, 300, 0.1), false); // 30%
  assert.equal(settleOpen('open', 120, 300, 0.1), true); // 40%
  assert.equal(settleOpen('open', 40, 300, 0.9), true); // quick flick right
  assert.equal(settleOpen('close', 220, 300, -0.1), true); // dragged 27%: stays open
  assert.equal(settleOpen('close', 180, 300, -0.1), false); // dragged 40%: closes
  assert.equal(settleOpen('close', 280, 300, -0.8), false); // quick flick left
});

test('page scroll is blocked only while the drawer follows a horizontal drag', () => {
  assert.equal(blocksScroll('open', 'h'), true);
  assert.equal(blocksScroll('close', 'h'), true);
  assert.equal(blocksScroll('open', 'v'), false); // vertical: let the chat scroll
  assert.equal(blocksScroll('open', null), false); // not decided yet
  assert.equal(blocksScroll(null, 'h'), false); // not a drawer gesture
});
