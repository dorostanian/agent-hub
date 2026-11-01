import assert from 'node:assert/strict';
import { test } from 'node:test';
import { linkParts, parseRef, refAttr } from './links.ts';

test('linkParts: bare web links, text around them kept', () => {
  assert.deepEqual(linkParts('see https://claude.ai/artifact/abc-123 now', null), [
    'see ',
    { url: 'https://claude.ai/artifact/abc-123' },
    ' now',
  ]);
  assert.deepEqual(linkParts('http://localhost:8447/?host=a#m12', null), [{ url: 'http://localhost:8447/?host=a#m12' }]);
  assert.deepEqual(linkParts('no links here', null), ['no links here']);
  assert.deepEqual(linkParts('ftp://x.y and javascript:alert(1)', null), ['ftp://x.y and javascript:alert(1)']);
});

test('linkParts: trailing punctuation is the sentence, balanced brackets stay', () => {
  assert.deepEqual(linkParts('PR: https://github.com/o/r/pull/7.', null), ['PR: ', { url: 'https://github.com/o/r/pull/7' }, '.']);
  assert.deepEqual(linkParts('(https://x.com/a), next', null), ['(', { url: 'https://x.com/a' }, '), next']);
  assert.deepEqual(linkParts('https://en.wikipedia.org/wiki/Foo_(bar)!', null), [
    { url: 'https://en.wikipedia.org/wiki/Foo_(bar)' },
    '!',
  ]);
});

test('linkParts: #w/#p message refs and known t<id> threads, only with refs on', () => {
  const msg = { ref: { kind: 'msg', id: 12 }, text: '#w12' };
  assert.deepEqual(linkParts('done, see #w12.', [5]), ['done, see ', msg, '.']);
  assert.deepEqual(linkParts('#p40', []), [{ ref: { kind: 'peer', id: 40 }, text: '#p40' }]);
  assert.deepEqual(linkParts('moved to t5 and #t5', [5]), [
    'moved to ',
    { ref: { kind: 'thread', id: 5 }, text: 't5' },
    ' and ',
    { ref: { kind: 'thread', id: 5 }, text: '#t5' },
  ]);
  assert.deepEqual(linkParts('see #w12', null), ['see #w12']);
});

test('linkParts: no refs inside words, paths, unknown threads or names like t3.micro', () => {
  for (const s of ['abc#w12', 'a/t5', 'st5', 't5x', '#w12x', 't3.micro', 'issue #12', 'w12']) {
    assert.deepEqual(linkParts(s, [3, 5]), [s], s);
  }
  assert.deepEqual(linkParts('t9 is not a thread', [5]), ['t9 is not a thread']);
});

test('ref attribute round trip', () => {
  assert.deepEqual(parseRef(refAttr({ kind: 'thread', id: 46 })), { kind: 'thread', id: 46 });
});
