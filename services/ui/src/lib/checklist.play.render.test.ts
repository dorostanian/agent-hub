import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// the checklist panel's play button sends the open items to the assistant; flagged items show
// a flag and their reason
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
        { id: 1, text: 'Deploy', status: 'open', kind: 'robot' },
        { id: 2, text: 'Push', status: 'open', blocked: 'waiting for Amin: approve push', kind: 'human' },
        { id: 3, text: 'Fix', status: 'working' },
      ],
    },
  ];
  store.view.m = 4;
  const body = render(Panel).body;
  assert.match(body, /data-checklist-play/);
  assert.match(body, /aria-label="Run checklist"/);
  assert.doesNotMatch(body, /data-checklist-refresh/);
  assert.equal(body.match(/data-check-flag/g)?.length, 1);
  // the flag is red (danger), the reason under the text in red too
  assert.match(body, /text-danger" data-check-flag/);
  assert.match(body, /text-danger" data-check-blocked/);
  // a kind icon per item, human first, then a divider, then robot
  assert.equal(body.match(/data-check-kind="human"/g)?.length, 1);
  assert.equal(body.match(/data-check-kind="robot"/g)?.length, 1);
  // no separate In progress section: running work shows in the activity strip
  assert.doesNotMatch(body, /data-checklist-section="working"/);
  assert.equal(body.match(/data-check-divider/g)?.length, 1);
  assert.ok(body.indexOf('>Push') < body.indexOf('>Deploy'));
  assert.match(body, /data-check-blocked[^>]*>waiting for Amin: approve push</);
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
