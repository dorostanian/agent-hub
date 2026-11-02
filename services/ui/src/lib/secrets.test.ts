import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MAX_SECRET_LENGTH, secretProblem, validSecretName } from './secrets.ts';

test('names are env var style: capitals, digits, underscore', () => {
  assert.ok(validSecretName('GITHUB_TOKEN'));
  assert.ok(validSecretName('A'));
  assert.ok(validSecretName('TOKEN2'));
  assert.ok(!validSecretName('github_token'));
  assert.ok(!validSecretName('1TOKEN'));
  assert.ok(!validSecretName('TOKEN-2'));
  assert.ok(!validSecretName(''));
  assert.ok(!validSecretName('A'.repeat(65)));
  assert.ok(validSecretName('A'.repeat(64)));
});

test('a secret is saved only with a valid name and a value', () => {
  assert.equal(secretProblem('GITHUB_TOKEN', 'ghp_abc'), '');
  assert.notEqual(secretProblem('github', 'ghp_abc'), '');
  assert.notEqual(secretProblem('GITHUB_TOKEN', '   '), '');
  assert.notEqual(secretProblem('GITHUB_TOKEN', 'x'.repeat(MAX_SECRET_LENGTH + 1)), '');
  assert.equal(secretProblem('GITHUB_TOKEN', 'x'.repeat(MAX_SECRET_LENGTH)), '');
});
