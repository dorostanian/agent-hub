import assert from 'node:assert/strict';
import { test } from 'node:test';
import { recallKey, sentTexts } from './recall.ts';

const k = (key: string, more = {}) => ({ key, shiftKey: false, altKey: false, metaKey: false, ctrlKey: false, isComposing: false, ...more });
const box = (text: string, at = -1, caret = text.length) => ({ at, texts: ['third', 'two\nlines', 'first'], text, start: caret, end: caret });

test('only typed messages of the user, newest first, each once', () => {
  const msgs = [
    { direction: 'in', kind: 'text', text: 'first' },
    { direction: 'out', kind: 'text', text: 'answer' },
    { direction: 'in', kind: 'button', text: 'Yes' },
    { direction: 'in', kind: 'voice', text: '' },
    { direction: 'in', kind: 'photo', text: 'caption' },
    { direction: 'in', kind: 'peer', text: 'from a peer' },
    { direction: 'in', kind: 'text', text: 'second' },
    { direction: 'in', kind: 'text', text: 'first' },
  ] as const;
  assert.deepEqual(sentTexts([...msgs]), ['first', 'second']);
});

test('ArrowUp in an empty box shows the last sent message, again goes older', () => {
  assert.equal(recallKey(k('ArrowUp'), box('')), 0);
  assert.equal(recallKey(k('ArrowUp'), box('third', 0)), 1);
  assert.equal(recallKey(k('ArrowUp'), box('first', 2)), null); // oldest: nothing further back
});

test('ArrowDown goes newer and back to the empty box', () => {
  assert.equal(recallKey(k('ArrowDown'), box('first', 2)), 1);
  assert.equal(recallKey(k('ArrowDown'), box('third', 0)), -1);
  assert.equal(recallKey(k('ArrowDown'), box('')), null);
});

test('a draft or an edited entry keeps normal caret moves', () => {
  assert.equal(recallKey(k('ArrowUp'), box('my draft')), null);
  assert.equal(recallKey(k('ArrowUp'), box('third edited', 0)), null);
  assert.equal(recallKey(k('ArrowDown'), box('third edited', 0)), null);
});

test('multi-line entry: Up only from the first line, Down only from the last', () => {
  assert.equal(recallKey(k('ArrowUp'), box('two\nlines', 1)), null); // caret at the end, on line 2
  assert.equal(recallKey(k('ArrowUp'), box('two\nlines', 1, 2)), 2);
  assert.equal(recallKey(k('ArrowDown'), box('two\nlines', 1, 2)), null);
  assert.equal(recallKey(k('ArrowDown'), box('two\nlines', 1)), 0);
});

test('modifiers, IME composing and a selection leave the key alone', () => {
  assert.equal(recallKey(k('ArrowUp', { shiftKey: true }), box('')), null);
  assert.equal(recallKey(k('ArrowUp', { metaKey: true }), box('')), null);
  assert.equal(recallKey(k('ArrowUp', { isComposing: true }), box('')), null);
  assert.equal(recallKey(k('ArrowUp'), { ...box('third', 0), start: 0, end: 5 }), null);
  assert.equal(recallKey(k('Enter'), box('')), null);
});

test('nothing sent yet: ArrowUp does nothing', () => {
  assert.equal(recallKey(k('ArrowUp'), { ...box(''), texts: [] }), null);
});
