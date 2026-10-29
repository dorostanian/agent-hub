import assert from 'node:assert/strict';
import { test } from 'node:test';
import { cleanCommands, draftKey, newCommand, validCommands } from './commands.ts';

test('draft is not reloaded on host updates while open', () => {
  const opened = draftKey(true, 'personal');
  // an SSE host event re-runs the effect with the same panel and host: same key, keep the draft
  assert.equal(draftKey(true, 'personal'), opened);
  assert.notEqual(draftKey(true, 'mondrio'), opened);
  assert.equal(draftKey(false, 'personal'), null);
});

test('blank new rows are dropped on save, not while editing', () => {
  const draft = [newCommand(), { ...newCommand(), name: ' car ', text: 'car status', args: '' }];
  assert.equal(validCommands(draft), false); // the blank row is still there in the editor
  const out = cleanCommands(draft);
  assert.deepEqual(out.map((c) => [c.name, c.args]), [['car', null]]);
  assert.equal(validCommands(out), true);
  assert.equal(validCommands([...out, { ...newCommand(), name: 'car' }]), false);
  assert.equal(validCommands([{ ...newCommand(), name: 'Bad Name', text: 'x' }]), false);
});
