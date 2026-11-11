import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// the checklist panel's refresh button fetches the thread's checklist and the host's status again
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('checklist: refresh button in the header, refreshChecklist replaces stale checklist and status', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { store, refreshChecklist } = await vite.ssrLoadModule('/src/lib/store.svelte.ts');
  const Panel = (await vite.ssrLoadModule('/src/components/ChecklistPanel.svelte')).default;
  store.hosts = [{ name: 'm', online: true, last_read_id: 0, status_html: '<b>Working on</b><br>• Old work' }];
  store.current = 'm';
  store.checklistShown = true;
  store.threads.m = [{ id: 4, title: 'Hub', count: 3, pins: [], checklist: [{ id: 1, text: 'Stale item', status: 'open' }] }];
  store.view.m = 4;
  let body = render(Panel).body;
  assert.match(body, /data-checklist-refresh/);
  assert.match(body, /aria-label="Refresh checklist"/);
  assert.match(body, /Stale item/);

  const urls: string[] = [];
  globalThis.fetch = (async (url: string) => {
    urls.push(String(url));
    if (String(url).endsWith('/threads'))
      return new Response(JSON.stringify([{ id: 4, title: 'Hub', count: 3, pins: [], checklist: [{ id: 2, text: 'Fresh item', status: 'open' }] }]));
    return new Response(JSON.stringify([{ name: 'm', online: true, last_read_id: 0, status_html: '<b>Working on</b><br>• New work' }]));
  }) as typeof fetch;
  await refreshChecklist('m');
  assert.ok(urls.some((u) => u.endsWith('/threads')));
  assert.ok(urls.some((u) => u.endsWith('/api/hosts')));
  body = render(Panel).body;
  assert.match(body, /Fresh item/);
  assert.doesNotMatch(body, /Stale item/);
  assert.match(body, /New work/);
  assert.doesNotMatch(body, /Old work/);
  await vite.close();
});
