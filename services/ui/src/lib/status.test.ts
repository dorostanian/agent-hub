import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buttonState, canReply } from './status.ts';

test('waiting item buttons: idle, then sending/answered marks the choice', () => {
  const item = { text: 'VAT Q3', buttons: ['Paid', 'Later'], answer: null };
  assert.equal(buttonState(item, 'Paid', null), 'idle');
  assert.equal(buttonState(item, 'Paid', 'Paid'), 'chosen'); // in flight
  assert.equal(buttonState(item, 'Later', 'Paid'), 'dim');
  const done = { ...item, answer: 'Later' };
  assert.equal(buttonState(done, 'Later', null), 'chosen');
  assert.equal(buttonState(done, 'Paid', null), 'dim');
});

test('typed reply locks the item: buttons dim, no second reply box', () => {
  const item = { text: 'VAT Q3', buttons: ['Paid', 'Later'], answer: null, reply: null };
  assert.equal(canReply(item, null, false), true);
  assert.equal(canReply(item, null, true), false); // sending
  assert.equal(buttonState(item, 'Paid', null, true), 'dim');
  const done = { ...item, reply: 'paid via bunq' };
  assert.equal(canReply(done, null, false), false);
  assert.equal(buttonState(done, 'Paid', null), 'dim');
  assert.equal(canReply({ ...item, answer: 'Paid' }, null, false), false); // tapped
  assert.equal(canReply(item, 'Paid', false), false); // tap in flight
});
