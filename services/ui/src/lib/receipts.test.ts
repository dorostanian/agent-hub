import assert from 'node:assert/strict';
import { test } from 'node:test';
import { answerText, answeredIds, answersTo, receipt, shownReactions } from './receipts.ts';

const sent = { id: 5, direction: 'in' as const, kind: 'text', reactions: [] as string[], delivered_at: null, seen_at: null };

test('receipt steps: delivered, seen, working, answered', () => {
  assert.equal(receipt(sent, false), null);
  assert.equal(receipt({ ...sent, delivered_at: 't' }, false), 'delivered');
  assert.equal(receipt({ ...sent, delivered_at: 't', seen_at: 't' }, false), 'seen');
  assert.equal(receipt({ ...sent, delivered_at: 't', reactions: ['👀'] }, false), 'seen');
  assert.equal(receipt({ ...sent, seen_at: 't', reactions: ['👀', '👨‍💻'] }, false), 'working');
  assert.equal(receipt({ ...sent, seen_at: 't' }, true), 'answered');
});

test('a message not typed into the session yet waits with a clock, old ones do not', () => {
  const now = Date.parse('2026-11-02T10:00:00Z');
  const at = (iso: string) => ({ ...sent, created_at: iso });
  assert.equal(receipt(at('2026-11-02T09:59:58Z'), false, now), 'queued');
  assert.equal(receipt({ ...at('2026-11-02T09:59:58Z'), delivered_at: 't' }, false, now), 'delivered');
  assert.equal(receipt(at('2026-10-29T08:00:00Z'), false, now), null);
  assert.equal(receipt(at('2026-11-02T09:59:58Z'), true, now), 'answered');
});

test('no receipt on assistant, peer or unsent messages', () => {
  assert.equal(receipt({ ...sent, direction: 'out', delivered_at: 't' }, true), null);
  assert.equal(receipt({ ...sent, kind: 'peer', delivered_at: 't' }, false), null);
  assert.equal(receipt({ ...sent, id: -1, pending: true }, false), null);
});

test('receipt reactions hidden on own messages only', () => {
  assert.deepEqual(shownReactions({ ...sent, reactions: ['👀', '👨‍💻', '✅'] }), ['✅']);
  assert.deepEqual(shownReactions({ ...sent, direction: 'out', reactions: ['👀'] }), ['👀']);
});

test('answered ids come from assistant replies', () => {
  const list = [
    { direction: 'in', kind: 'text', reply_to: null },
    { direction: 'out', kind: 'text', reply_to: 3 },
    { direction: 'out', kind: 'peer', reply_to: 4 },
    { direction: 'out', kind: 'text', reply_to: 5, text: '⚠️ #w5 may not have reached the assistant' },
    { direction: 'out', kind: 'notice', reply_to: 6, text: '📥 Received, queued' },
  ];
  assert.deepEqual([...answeredIds(list)], [3]);
});

test('answers to a message: assistant replies only, with their thread', () => {
  const list = [
    { id: 3, direction: 'in', kind: 'text', reply_to: null },
    { id: 4, direction: 'out', kind: 'text', reply_to: 3, thread_id: 7 },
    { id: 5, direction: 'in', kind: 'text', reply_to: 3 },
    { id: 6, direction: 'out', kind: 'peer', reply_to: 3 },
    { id: 7, direction: 'out', kind: 'text', reply_to: 3, text: '⚠️ #w3 may not have reached the assistant' },
    { id: 8, direction: 'out', kind: 'text', reply_to: 9 },
    { id: 10, direction: 'out', kind: 'text', reply_to: 3 },
  ];
  assert.deepEqual(answersTo(list, 3), [
    { id: 4, thread_id: 7 },
    { id: 10, thread_id: null },
  ]);
  assert.deepEqual(answersTo(list, 4), []);
});

test('answer text for buttons, lists and forms', () => {
  assert.equal(answerText(null), '');
  assert.equal(answerText({ type: 'button', value: 'Yes' }), 'Yes');
  assert.equal(answerText({ type: 'select', value: ['a', 'c'] }), 'a, c');
  const fields = [{ name: 'qty', label: 'Quantity' }, { name: 'gift' }, { name: 'note' }];
  assert.equal(answerText({ type: 'form', value: { qty: 2, gift: true, note: '' } }, fields), 'Quantity: 2 · gift: yes');
});
