import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buttonState } from './status.ts';

test('waiting item buttons: idle, then sending/answered marks the choice', () => {
  const item = { text: 'VAT Q3', buttons: ['Paid', 'Later'], answer: null };
  assert.equal(buttonState(item, 'Paid', null), 'idle');
  assert.equal(buttonState(item, 'Paid', 'Paid'), 'chosen'); // in flight
  assert.equal(buttonState(item, 'Later', 'Paid'), 'dim');
  const done = { ...item, answer: 'Later' };
  assert.equal(buttonState(done, 'Later', null), 'chosen');
  assert.equal(buttonState(done, 'Paid', null), 'dim');
});
