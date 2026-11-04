import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bell } from './status.ts';
import { ANSWERED_MS, escCollapses, needLabel, stickyCards, stickyExpanded, stickyKey, threadNeeds, type Sticky } from './sticky.ts';

const NOW = Date.parse('2026-11-04T12:00:00Z');
const item = (text: string, extra = {}) => ({ text, buttons: ['Yes', 'No'], answer: null, ...extra });
const act = (id: number, extra = {}) => ({ id, action: true, due: null, done_at: null, thread_id: null as number | null, ...extra });
const host = (extra = {}) => ({ name: 'bmw', online: true, status_at: '2026-11-04T09:00:00Z', status_waiting: [], actions: [], ...extra });

test('thread needs: All takes the host, a thread its actions and items whose ref is its message', () => {
  const hs = [
    host({
      status_waiting: [item('Sign', { ref: 'w10' }), item('Pay', { ref: '#w20' }), item('Call')],
      actions: [act(1, { thread_id: 7 }), act(2, { thread_id: 8 }), act(3)],
    }),
    host({ name: 'mac', actions: [act(4, { thread_id: 7 })] }),
  ];
  const entries = bell(hs, NOW);
  const threadOf = (id: number) => ({ 10: 7, 20: 8 })[id];
  const keys = (view: 'all' | number) => threadNeeds(entries, 'bmw', view, threadOf).map(stickyKey).sort();
  assert.deepEqual(keys('all'), ['#1', '#2', '#3', 'bmw\nCall', 'bmw\nPay', 'bmw\nSign']);
  assert.deepEqual(keys(7), ['#1', 'bmw\nSign']);
  assert.deepEqual(keys(8), ['#2', 'bmw\nPay']);
  assert.deepEqual(keys(9), []);
});

test('sticky cards: open ones keep their place, new ones go last', () => {
  const a = bell([host({ actions: [act(1), act(2)] })], NOW);
  let s = stickyCards([], a, NOW);
  assert.deepEqual(s.map((x) => x.key), ['#1', '#2']);
  const b = bell([host({ actions: [act(3, { due: '2026-11-04T13:00:00Z' }), act(2), act(1)] })], NOW);
  s = stickyCards(s, b, NOW);
  assert.deepEqual(s.map((x) => x.key), ['#1', '#2', '#3']);
  assert.ok(s.every((x) => x.answeredAt === null));
});

test('sticky cards: an answered card stays a while with its answer, then goes', () => {
  const before = bell([host({ status_waiting: [item('Sign')], actions: [act(1)] })], NOW);
  let s: Sticky<(typeof before)[number]>[] = stickyCards([], before, NOW);
  // the action is done (gone from the bell), the item answered (still there, closed)
  const after = bell([host({ status_at: '2026-11-04T09:05:00Z', status_waiting: [item('Sign', { answer: 'Yes' })] })], NOW);
  s = stickyCards(s, after, NOW + 1000);
  assert.deepEqual(s.map((x) => [x.key, x.answeredAt]), [
    ['bmw\nSign', NOW + 1000],
    ['#1', NOW + 1000],
  ]);
  const w = s.find((x) => x.e.kind === 'waiting')!;
  assert.equal(w.e.kind === 'waiting' && w.e.item.answer, 'Yes');
  // still shown just before the time is up, gone after
  assert.equal(stickyCards(s, after, NOW + 1000 + ANSWERED_MS - 1).length, 2);
  assert.equal(stickyCards(s, after, NOW + 1000 + ANSWERED_MS).length, 0);
});

test('sticky cards: closed cards never shown open are left out', () => {
  const hs = [host({ status_waiting: [item('Old', { answer: 'No' })] })];
  assert.deepEqual(stickyCards([], bell(hs, NOW), NOW), []);
});

test('sticky open: few cards open by themselves, many start collapsed, a toggle wins', () => {
  assert.equal(stickyExpanded(1, null), true);
  assert.equal(stickyExpanded(2, null), true);
  assert.equal(stickyExpanded(3, null), false);
  assert.equal(stickyExpanded(5, true), true);
  assert.equal(stickyExpanded(1, false), false);
  assert.equal(needLabel(1), '1 needs you');
  assert.equal(needLabel(4), '4 need you');
});

test('escCollapses: only an open strip, nothing above it, not from a field that keeps its Escape', () => {
  assert.equal(escCollapses(true, false, 'none'), true);
  assert.equal(escCollapses(true, false, 'composer'), true); // empty composer, no quote
  assert.equal(escCollapses(false, false, 'none'), false); // already collapsed
  assert.equal(escCollapses(true, true, 'none'), false); // a panel, dialog or menu closes first
  assert.equal(escCollapses(true, false, 'field'), false); // composer text or quote, rename box, search
  assert.equal(escCollapses(true, false, 'none', true), false); // swallowed, e.g. recorder cancel
});
