import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chosenOf, TAP_MAX, tapState, tapText } from './openuiTap.ts';

test('tapText collapses whitespace and caps the length', () => {
  assert.equal(tapText('  deploy \n now '), 'deploy now');
  assert.equal(tapText('x'.repeat(500)).length, TAP_MAX);
  assert.equal(tapText(42), '');
  assert.equal(tapText('   '), '');
});

test('tapState: open until answered, then the sent one is chosen', () => {
  assert.equal(tapState(null, 'a'), 'open');
  assert.equal(tapState('deploy now', 'deploy  now'), 'chosen');
  assert.equal(tapState('deploy now', 'skip'), 'dim');
  assert.equal(tapState('', 'skip'), 'dim');
});

test('chosenOf reads the message answer', () => {
  assert.equal(chosenOf(null), null);
  assert.equal(chosenOf({ type: 'openui', value: 'go on' }), 'go on');
  assert.equal(chosenOf({ type: 'button', value: 'Yes' }), '');
});
