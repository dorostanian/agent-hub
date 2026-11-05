import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// w9643: the reply box cut a pasted 2400-char code at 1000 chars (input maxlength)
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('item and "Waiting on you" reply boxes take a long paste (REPLY_MAX)', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { REPLY_MAX } = await vite.ssrLoadModule('/src/lib/status.ts');
  const Items = (await vite.ssrLoadModule('/src/components/MsgItems.svelte')).default;
  const Waiting = (await vite.ssrLoadModule('/src/components/WaitingAnswer.svelte')).default;
  assert.equal(REPLY_MAX, 20000);
  const item = { text: 'Paste the code', buttons: [], input: true, answer: null, reply: null };
  const m = { id: 9643, host: 'm', direction: 'out', text: '', html: '', items: [item] };
  assert.match(render(Items, { props: { m } }).body, /maxlength="20000"/);
  const e = { host: 'm', online: true, index: 0, item };
  assert.match(render(Waiting, { props: { e } }).body, /maxlength="20000"/);
  await vite.close();
});
