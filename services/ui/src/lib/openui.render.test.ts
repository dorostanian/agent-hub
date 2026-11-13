import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// a Card with only children (no title) draws them; a program with errors keeps its code shown
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('openui: Card([...]) draws its children, a bad program keeps the code', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { library, drawable } = await vite.ssrLoadModule('/src/lib/openui.svelte.ts');
  const { createParser, Renderer } = await vite.ssrLoadModule('@openuidev/svelte-lang');
  const parser = createParser(library.toJSONSchema());
  const draw = (response: string) => render(Renderer, { props: { response, library } }).body;

  const card = 'root = Card([Text("x")])';
  assert.ok(drawable(parser.parse(card)));
  assert.match(draw(card), />x</);

  const table = 'root = Card([Table(["Item","Result"],[["a","b"]])])';
  assert.ok(drawable(parser.parse(table)));
  const body = draw(table);
  assert.match(body, /<table/);
  assert.match(body, /Item/);
  assert.match(body, />b</);

  // root exists but a prop was dropped: not drawable, so the code stays visible
  const bad = 'root = Stack([Stat(1, ["x"]), Text("ok")])';
  const r = parser.parse(bad);
  assert.ok(r.root);
  assert.ok(r.meta.errors.length);
  assert.equal(drawable(r), false);
  assert.equal(drawable(parser.parse('root = Stat(1, ["x"])')), false);
  await vite.close();
});
