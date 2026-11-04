import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bundleOf, isNewBuild } from './build.ts';

const page = (hash: string) => `<head><script type="module" crossorigin src="/assets/index-${hash}.js"></script></head>`;

test('bundleOf: the hashed bundle of a page or a script src, none in dev', () => {
  assert.equal(bundleOf(page('COo2d5fB')), '/assets/index-COo2d5fB.js');
  assert.equal(bundleOf('https://agent.example/assets/index-Cj_S-KWVfO.js'), '/assets/index-Cj_S-KWVfO.js');
  assert.equal(bundleOf('<script type="module" src="/src/main.ts"></script>'), null);
  assert.equal(bundleOf(undefined), null);
});

test('isNewBuild: only when both builds are known and differ', () => {
  assert.equal(isNewBuild('/assets/index-old.js', page('new')), true);
  assert.equal(isNewBuild('/assets/index-new.js', page('new')), false);
  // dev server, or an error page from the proxy: no reload
  assert.equal(isNewBuild(null, page('new')), false);
  assert.equal(isNewBuild('/assets/index-old.js', '502 Bad Gateway'), false);
});
