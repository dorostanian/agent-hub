import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// ThreadSummary rendered (server side) from the thread list as the hub sends it; the store's
// clock keeps running, so `npm test` force-exits when the tests are done
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('ThreadSummary: a thread tab shows its summary and time, empty ones show none, no pick opens the Inbox', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { loadThreads, store } = await vite.ssrLoadModule('/src/lib/store.svelte.ts');
  const C = (await vite.ssrLoadModule('/src/components/ThreadSummary.svelte')).default;
  store.hosts = [{ name: 'm', last_read_id: 0 }];
  store.current = 'm';
  store.view.m = 4;
  // GET /api/hosts/m/threads as the hub sends it
  const rows = [
    { id: 4, title: 'Hub', count: 9, pins: [], summary: 'Lease signed, keys on Friday.', summary_at: '2026-11-04T11:53:34Z' },
    { id: 5, title: 'Other', count: 1, pins: [], summary: null, summary_at: null },
    { id: 6, title: 'Inbox', count: 2, pins: [], summary: 'Two alerts to file.', summary_at: null, inbox: true },
  ];
  globalThis.fetch = (async () => new Response(JSON.stringify(rows))) as typeof fetch;
  await loadThreads('m');
  const body = render(C).body;
  assert.match(body, /data-thread-summary/);
  assert.match(body, /Lease signed, keys on Friday\./);
  assert.match(body, /datetime="2026-11-04T11:53:34Z"/);
  store.view.m = 5;
  assert.doesNotMatch(render(C).body, /data-thread-summary/);
  // no tab picked (or the old All tab): the Inbox
  store.view.m = 'all';
  assert.match(render(C).body, /Two alerts to file\./);
  await vite.close();
});
