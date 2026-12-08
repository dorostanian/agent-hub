import assert from 'node:assert/strict';
import { test } from 'node:test';
import { completeShortcode, EMOJI, emojiFor, emojiQuery, insertEmoji, searchEmoji } from './emoji.ts';

const q = (t: string) => emojiQuery(t, t.length);

test('a colon and 2+ letters at the caret is a query', () => {
  assert.deepEqual(q(':sm'), { start: 0, q: 'sm' });
  assert.deepEqual(q('nice :Thumbs'), { start: 5, q: 'thumbs' });
  assert.deepEqual(q('(:fi'), { start: 1, q: 'fi' });
  assert.equal(q(':s'), null);
  assert.equal(q('hi :sm more'), null); // caret past a space
  // only up to the caret
  assert.deepEqual(emojiQuery('go :rock now', 8), { start: 3, q: 'rock' });
});

test('no query in times, links, words or code', () => {
  assert.equal(q('at 10:30'), null);
  assert.equal(q('at 10:30am'), null);
  assert.equal(q('see https://exa'), null);
  assert.equal(q('note:todo'), null);
  assert.equal(q('run `a :sm'), null);
  assert.equal(q('```\nx :fire'), null);
  assert.deepEqual(q('`a` :fire'), { start: 4, q: 'fire' });
  assert.equal(q(':12'), null); // digits only
});

test('search: prefix first, then contains, one row per emoji', () => {
  const names = searchEmoji('heart').map((e) => e.name);
  assert.equal(names[0], 'heart');
  assert.ok(names.includes('heart_eyes'));
  assert.ok(searchEmoji('eyes').some((e) => e.name === 'heart_eyes'));
  const thumbs = searchEmoji('thumbs');
  assert.equal(new Set(thumbs.map((e) => e.emoji)).size, thumbs.length);
  assert.equal(searchEmoji('s', 5).length, 5);
  assert.deepEqual(searchEmoji('zzzqqq'), []);
});

test('the list parses into name and emoji pairs', () => {
  assert.ok(EMOJI.length > 300);
  for (const e of EMOJI) assert.match(e.name, /^[a-z0-9_+-]+$/, e.name);
  assert.equal(emojiFor('smile'), '😄');
  assert.equal(emojiFor('+1'), '👍');
});

test('insert replaces the query with the emoji and a space', () => {
  assert.deepEqual(insertEmoji('hi :fi', 3, 6, '🔥'), { text: 'hi 🔥 ', caret: 6 });
  assert.deepEqual(insertEmoji('hi :fi there', 3, 6, '🔥'), { text: 'hi 🔥 there', caret: 6 });
});

test('a full :name: becomes its emoji', () => {
  assert.deepEqual(completeShortcode('ok :smile:', 10), { text: 'ok 😄', caret: 5 });
  assert.deepEqual(completeShortcode(':+1: x', 4), { text: '👍 x', caret: 2 });
  assert.equal(completeShortcode('ok :nope_not_one:', 17), null);
  assert.equal(completeShortcode('at 10:30:', 9), null);
  assert.equal(completeShortcode('`:smile:', 8), null);
  assert.equal(completeShortcode('a:smile:', 8), null);
});
