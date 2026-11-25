import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';
import { summarizeText } from './worker.ts';

// AgentList rendered (server side): a running agent shows the busy spinner, a finished one the plain dot
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('AgentList: running agents spin, finished agents keep the dot', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { store } = await vite.ssrLoadModule('/src/lib/store.svelte.ts');
  const C = (await vite.ssrLoadModule('/src/components/AgentList.svelte')).default;
  store.hosts = [{ name: 'm', online: true, last_read_id: 0, agents: { active: [{ id: 'a1', description: 'build ui', finished: false, shells: 2 }], finished: [] } }];
  store.current = 'm';
  store.view.m = 'all';
  store.messages.m = [
    { id: 1, kind: 'notice', text: '⏳ old work', worker: 'old fix', created_at: '2026-11-25T09:00:00Z' },
    { id: 2, kind: 'notice', text: '⏳ building', worker: 'build ui', created_at: '2026-11-25T09:01:00Z' },
  ];
  const body = render(C).body;
  const row = (name: string) => body.slice(body.indexOf(`data-agent-item="${name}"`), body.indexOf('</button>', body.indexOf(`data-agent-item="${name}"`)));
  assert.match(row('build ui'), /data-agent-busy/);
  assert.match(row('build ui'), /class="spinner\s*"[^>]*aria-label="running"/);
  // an agent kept busy by its background shells says so on hover
  assert.match(body, /title="build ui · running · 2 shells"/);
  assert.doesNotMatch(row('old fix'), /data-agent-busy|spinner/);
  assert.match(row('old fix'), /aria-label="ended"/);
  // the Summarize subagents button sits under the list once the thread has subagents
  assert.match(body, /data-agent-summarize[^>]*>[\s\S]*?Summarize subagents/);
  await vite.close();
});

test('summarizeText: the Summarize subagents message names the thread', () => {
  assert.equal(summarizeText(4), '[agents] summarize t4');
  assert.equal(summarizeText('all'), '[agents] summarize');
});
