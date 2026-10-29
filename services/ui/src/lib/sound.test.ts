import assert from 'node:assert/strict';
import { test } from 'node:test';
import { shouldPlay } from './sound.ts';

const base = { direction: 'out' as const, live: true, fresh: true, visible: true, enabled: true };

test('plays for a live, new assistant message with the host toggle on', () => {
  assert.equal(shouldPlay(base), true);
});

test('never plays for own messages, history, updates, hidden app, or a muted host', () => {
  assert.equal(shouldPlay({ ...base, direction: 'in' }), false);
  assert.equal(shouldPlay({ ...base, kind: 'peer' }), false);
  assert.equal(shouldPlay({ ...base, live: false }), false);
  assert.equal(shouldPlay({ ...base, fresh: false }), false);
  assert.equal(shouldPlay({ ...base, visible: false }), false);
  assert.equal(shouldPlay({ ...base, enabled: false }), false);
});
