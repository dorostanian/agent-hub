import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import { loadDraft, saveDraft } from './drafts.ts';

const mem = new Map<string, string>();
Object.assign(globalThis, {
  localStorage: {
    getItem: (k: string) => mem.get(k) ?? null,
    setItem: (k: string, v: string) => void mem.set(k, v),
    removeItem: (k: string) => void mem.delete(k),
  },
});
beforeEach(() => mem.clear());

test('each assistant keeps its own draft', () => {
  saveDraft('amin', 'hello amin');
  saveDraft('bmw', 'hello bmw');
  assert.equal(loadDraft('amin'), 'hello amin');
  assert.equal(loadDraft('bmw'), 'hello bmw');
});

test('no draft reads as empty', () => {
  assert.equal(loadDraft('mondrio'), '');
});

test('clearing one draft (after a send) leaves the others', () => {
  saveDraft('amin', 'a');
  saveDraft('bmw', 'b');
  saveDraft('amin', '');
  assert.equal(loadDraft('amin'), '');
  assert.equal(mem.has('draft:amin'), false);
  assert.equal(loadDraft('bmw'), 'b');
});

test('storage errors are swallowed', () => {
  const ls = globalThis.localStorage;
  Object.assign(globalThis, {
    localStorage: {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
      removeItem: () => {
        throw new Error('blocked');
      },
    },
  });
  try {
    assert.equal(loadDraft('amin'), '');
    assert.doesNotThrow(() => saveDraft('amin', 'x'));
  } finally {
    Object.assign(globalThis, { localStorage: ls });
  }
});
