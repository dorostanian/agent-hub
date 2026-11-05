import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// Working on / Done today sit in the checklist panel, the status line above the composer is a
// plain line that opens nothing (rendered server side, as ThreadSummary)
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('status: in the checklist panel with no thread yet and on thread tabs, the status line opens no popup', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { store } = await vite.ssrLoadModule('/src/lib/store.svelte.ts');
  const Panel = (await vite.ssrLoadModule('/src/components/ChecklistPanel.svelte')).default;
  const Line = (await vite.ssrLoadModule('/src/components/StatusLine.svelte')).default;
  store.hosts = [
    {
      name: 'm',
      online: true,
      last_read_id: 0,
      status_html: '<b>Working on</b><br>• Running hub tests<br><b>Done today</b><br>• Shipped the panel',
      status_at: '2026-11-05T09:00:00Z',
      activity: { state: 'busy', last: { text: 'Bash: task build', at: '2026-11-05T09:01:00Z' } },
    },
  ];
  store.current = 'm';
  store.checklistShown = true;
  // a host with no threads yet has no tab
  store.threads.m = [];
  store.view.m = 'all';
  let body = render(Panel).body;
  assert.match(body, /data-checklist="panel"/);
  assert.match(body, /data-checklist-section="status"/);
  assert.match(body, /Running hub tests/);
  assert.match(body, /Shipped the panel/);
  assert.match(body, /Last activity.*Bash: task build/);
  assert.doesNotMatch(body, /Add an item/);

  store.threads.m = [{ id: 4, title: 'Hub', count: 3, pins: [], checklist: [{ id: 1, text: 'Fix SSE reconnect', status: 'open' }] }];
  store.view.m = 4;
  body = render(Panel).body;
  assert.match(body, /data-checklist-section="status"/);
  assert.match(body, /Running hub tests/);
  assert.match(body, /Fix SSE reconnect/);
  assert.match(body, /Work on this/);
  // Work on this opens a comment box first (closed until tapped), Run sends it
  assert.match(body, /aria-label="Work on this: Fix SSE reconnect" aria-expanded="false"/);
  assert.doesNotMatch(body, /data-check-comment/);
  assert.match(body, /Add an item/);

  const line = render(Line).body;
  assert.match(line, /data-status-line/);
  assert.doesNotMatch(line, /aria-expanded/);
  assert.doesNotMatch(line, /<button/);
  assert.doesNotMatch(line, /Done today|Subagents|Last activity/);
  await vite.close();
});
