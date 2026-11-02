import assert from 'node:assert/strict';
import { test } from 'node:test';
import { hitPlace, hitView } from './search.ts';

test('a hit opens its thread, or All when it has none', () => {
  assert.equal(hitView({ thread_id: 7 }), 7);
  assert.equal(hitView({ thread_id: null }), 'all');
});

test('a hit names its thread, or says it has none', () => {
  assert.equal(hitPlace({ thread: 'Tax return' }), 'Tax return');
  assert.equal(hitPlace({ thread: null }), 'No thread');
});
