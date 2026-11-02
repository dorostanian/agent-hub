import assert from 'node:assert/strict';
import { test } from 'node:test';
import { HUB_TABS, loadHubTab, pickHubTab, saveHubTab, visibleHubTabs } from './hubtabs.ts';

test('peers tab only with two or more hosts', () => {
  assert.ok(!visibleHubTabs(1).includes('peers'));
  assert.ok(!visibleHubTabs(0).includes('peers'));
  assert.deepEqual(visibleHubTabs(3), [...HUB_TABS]);
});

test('saved tab is kept while shown, else the first tab', () => {
  assert.equal(pickHubTab('voice', HUB_TABS), 'voice');
  assert.equal(pickHubTab('peers', visibleHubTabs(1)), 'effort');
  assert.equal(pickHubTab('nope', HUB_TABS), 'effort');
  assert.equal(pickHubTab(null, HUB_TABS), 'effort');
});

test('storage errors are swallowed', () => {
  // no localStorage in node: reads give null, writes do nothing
  assert.equal(loadHubTab(), null);
  assert.doesNotThrow(() => saveHubTab('pin'));
});
