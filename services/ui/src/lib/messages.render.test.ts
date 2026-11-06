import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// a tab's messages on their way: the spinner in the message area, not the empty-state text;
// an older page on its way: a spinner in place of Load older (rendered server side)
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('messages: spinner while a tab or an older page loads', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { store } = await vite.ssrLoadModule('/src/lib/store.svelte.ts');
  const Messages = (await vite.ssrLoadModule('/src/components/Messages.svelte')).default;
  store.hosts = [{ name: 'm', online: true, last_read_id: 0 }];
  store.current = 'm';
  store.threads.m = [{ id: 4, title: 'Hub', count: 0, pins: [], checklist: [] }];
  store.view.m = 4;
  store.messages.m = [];

  store.loading.m = true;
  let body = render(Messages).body;
  assert.match(body, /class="spinner[^"]*"[^>]*role="status"/);
  assert.doesNotMatch(body, /No messages in/);

  store.loading.m = false;
  body = render(Messages).body;
  assert.doesNotMatch(body, /class="spinner/);
  assert.match(body, /No messages in Hub yet/);

  store.hasMore.m = true;
  body = render(Messages).body;
  assert.match(body, /Load older/);
  store.older.m = true;
  body = render(Messages).body;
  assert.match(body, /class="spinner/);
  assert.doesNotMatch(body, /Load older/);
  await vite.close();
});
