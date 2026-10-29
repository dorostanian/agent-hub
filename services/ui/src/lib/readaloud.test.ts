import assert from 'node:assert/strict';
import { test } from 'node:test';
import { naturalText, readAloud, type ReadDeps } from './readaloud.ts';

test('naturalText skips emoji, code, links, quotes and markup like the hub', () => {
  const html =
    '📬 <b>Mail</b>\n• VAT Q3 <code>€22,543</code> due 31 Oct ✅\n' +
    '• see <a href="https://x.test/a">the invoice</a> https://raw.example/u\n' +
    '<pre>ls -la</pre><blockquote>you said</blockquote>Thanks &amp; bye 👋';
  assert.equal(naturalText(html), 'Mail. VAT Q3 due 31 Oct. see the invoice. Thanks & bye.');
  assert.equal(naturalText('<a href="https://a.b">https://a.b</a>'), '');
  assert.equal(naturalText('🚀✅'), '');
  assert.equal(naturalText('a<br>b'), 'a. b.');
  assert.ok(naturalText('word '.repeat(2000)).length <= 3000);
});

function deps(over: Partial<ReadDeps> & { status?: number } = {}) {
  const log: string[] = [];
  const d: ReadDeps = {
    fetchSpeech: async (id) => {
      log.push(`fetch ${id}`);
      const status = over.status ?? 200;
      return { ok: status < 300, status, blob: async () => new Blob(['wav']) };
    },
    play: async () => void log.push('play'),
    fallback: (t) => void log.push(`browser ${t}`),
    ...over,
  };
  return { d, log };
}

test('Gemini audio from the hub when it has a key', async () => {
  const { d, log } = deps();
  assert.equal(await readAloud(5, '<b>Hi</b> 🚀', '', d), 'gemini');
  assert.deepEqual(log, ['fetch 5', 'play']);
});

test('browser voice when the hub has no key, Gemini fails or the network is down', async () => {
  for (const status of [409, 502, 500]) {
    const { d, log } = deps({ status });
    assert.equal(await readAloud(5, '<b>Hi</b> 🚀', '', d), 'browser');
    assert.deepEqual(log, ['fetch 5', 'browser Hi.']);
  }
  const { d, log } = deps({ fetchSpeech: async () => Promise.reject(new Error('offline')) });
  assert.equal(await readAloud(5, '', 'voice transcript', d), 'browser');
  assert.deepEqual(log, ['browser voice transcript']);
});

test('playback refused (autoplay) falls back to the browser voice', async () => {
  const { d, log } = deps({ play: async () => Promise.reject(new Error('NotAllowedError')) });
  assert.equal(await readAloud(5, 'Hi', '', d), 'browser');
  assert.deepEqual(log, ['fetch 5', 'browser Hi.']);
});

test('nothing to read, unsent bubbles and a stop during loading', async () => {
  const none = deps({ status: 422 });
  assert.equal(await readAloud(5, '🚀', '', none.d), 'none');
  assert.deepEqual(none.log, ['fetch 5']);
  const unsent = deps();
  assert.equal(await readAloud(-1, 'Hi', '', unsent.d), 'browser');
  assert.deepEqual(unsent.log, ['browser Hi.']);
  const stopped = deps({ aborted: () => true });
  assert.equal(await readAloud(5, 'Hi', '', stopped.d), 'aborted');
  assert.deepEqual(stopped.log, ['fetch 5']);
});
