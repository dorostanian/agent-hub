import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// the checklist panel's play button sends the open items to the assistant, refresh asks it to
// check them against the current status; compact rows, flagged items show a flag
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('checklist: play button in the header, flagged items render with their reason', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { store } = await vite.ssrLoadModule('/src/lib/store.svelte.ts');
  const Panel = (await vite.ssrLoadModule('/src/components/ChecklistPanel.svelte')).default;
  store.hosts = [{ name: 'm', online: true, last_read_id: 0 }];
  store.current = 'm';
  store.checklistShown = true;
  store.threads.m = [
    {
      id: 4,
      title: 'Hub',
      count: 3,
      pins: [],
      checklist: [
        { id: 1, text: 'Deploy', status: 'open', kind: 'robot', created_at: '2026-11-20T10:00:00Z' },
        { id: 2, text: 'Push', status: 'open', blocked: 'waiting for Amin: approve push', kind: 'human', created_at: '2026-11-24T10:00:00Z' },
        { id: 3, text: 'Fix', status: 'working' },
      ],
    },
  ];
  store.view.m = 4;
  const body = render(Panel).body;
  assert.match(body, /data-checklist-play/);
  assert.match(body, /aria-label="Run checklist"/);
  // the refresh button sits beside play
  assert.match(body, /data-checklist-refresh/);
  assert.ok(body.indexOf('data-checklist-refresh') < body.indexOf('data-checklist-play'));
  // compact rows: a flag (red) on the flagged one, a dot on the rest, the reason in the tooltip,
  // shown inline only when the row is tapped open
  assert.equal(body.match(/data-check-flag/g)?.length, 1);
  assert.match(body, /text-danger\/80" data-check-flag/);
  assert.equal(body.match(/data-check-dot/g)?.length, 1);
  assert.match(body, /title="Push\nWaiting: waiting for Amin: approve push"/);
  assert.doesNotMatch(body, /data-check-blocked/);
  assert.equal(body.match(/data-check-age/g)?.length, 2);
  // a kind icon per item, human first, then robot, no divider
  assert.equal(body.match(/data-check-kind="human"/g)?.length, 1);
  assert.equal(body.match(/data-check-kind="robot"/g)?.length, 1);
  assert.doesNotMatch(body, /data-check-divider/);
  // no separate In progress section: running work shows in the activity strip
  assert.doesNotMatch(body, /data-checklist-section="working"/);
  assert.ok(body.indexOf('>Push') < body.indexOf('>Deploy'));
  await vite.close();
});

test('checklist: playText lists the open items for the assistant', async () => {
  const { playText } = await import('./checklist.ts');
  const long = 'x'.repeat(250);
  assert.equal(
    playText(4, [
      { id: 1, text: 'Deploy', status: 'open' },
      { id: 2, text: 'Push', status: 'open', blocked: 'waiting for Moe review', kind: 'human' },
      { id: 3, text: long, status: 'open' },
    ] as never),
    `[checklist] play t4: 3 open items\nc1 [robot] Deploy\nc2 [human] Push (waiting: waiting for Moe review)\nc3 [robot] ${'x'.repeat(200)}`,
  );
  assert.equal(playText(5, [{ id: 9, text: 'One', status: 'open' }] as never), '[checklist] play t5: 1 open item\nc9 [robot] One');
});

test('checklist: refreshText asks the assistant to check the thread against the current status', async () => {
  const { refreshText } = await import('./checklist.ts');
  assert.equal(refreshText(4), '[checklist] refresh t4');
});
