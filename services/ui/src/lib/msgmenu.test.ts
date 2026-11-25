import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ACTIONS, applyPrefs, forwardText, htmlText, menuActions, mergeAnswers, messageText, moved, msgRef, nextAnswer, peerPreview, normalizePrefs, placeMenu } from './msgmenu.ts';
import type { Msg } from './types.ts';

const msg = (over: Partial<Msg> = {}): Msg => ({
  id: 12,
  host: 'mac',
  direction: 'out',
  kind: 'text',
  text: '',
  html: 'Hello <b>there</b>',
  reply_to: null,
  buttons: null,
  form: null,
  select: null,
  answer: null,
  reactions: [],
  audio_url: null,
  user: null,
  created_at: '2026-10-29T10:00:00Z',
  ...over,
});

const env = { touch: false, tts: true, others: 2 };

test('html becomes plain text: tags dropped, br to newline, entities decoded', () => {
  assert.equal(htmlText('<b>Done</b><br>• a &amp; b<br/>x &lt; y &gt; z'), 'Done\n• a & b\nx < y > z');
  assert.equal(htmlText('<pre>code\nline</pre>\n<a href="https://x.io">link</a>'), 'code\nline\nlink');
  assert.equal(htmlText('&quot;q&quot; &#39;s&#39; &#x1F600; &nbsp;&unknown;'), '"q" \'s\' 😀  &unknown;');
  assert.equal(htmlText('  <i></i>  '), '');
});

test('html text keeps words of separate blocks apart (reply preview of w1774 read "2 newbunq:")', () => {
  assert.equal(htmlText('🔎 <b>Check-in: 2 new</b>\n• <b>bunq:</b> <b>€70</b>\n• Meet <a href="https://x.io">link</a>'), '🔎 Check-in: 2 new\n• bunq: €70\n• Meet link');
  const table = '<b>t</b><table><thead><tr><th>a</th><th>b</th></tr></thead><tbody><tr><td>x</td><td>1</td></tr></tbody></table>next';
  assert.equal(htmlText(table), 't\na b\nx 1\nnext');
  assert.equal(htmlText('<blockquote>q</blockquote>\nanswer<pre>code</pre>end'), 'q\nanswer\ncode\nend');
  assert.equal(htmlText('a<br><br>b'), 'a\n\nb');
});

test('message text falls back to the raw text (voice transcript)', () => {
  assert.equal(messageText(msg({ html: '', text: ' spoken words ' })), 'spoken words');
  assert.equal(messageText(msg({ html: '<b>x</b>', text: 'raw' })), 'x');
  assert.equal(messageText(msg({ html: '', text: '' })), '');
});

test('message ref: w for web messages, p with the shared id for peers', () => {
  assert.equal(msgRef(msg()), 'w12');
  assert.equal(msgRef(msg({ kind: 'peer', peer_ref: 7 })), 'p7');
  assert.equal(msgRef(msg({ kind: 'peer', peer_ref: null })), 'p12');
});

test('assistant text message: everything but select on desktop', () => {
  assert.deepEqual(menuActions(msg(), env), ['reply', 'copy', 'speak', 'forward', 'move', 'copy-id']);
  assert.deepEqual(menuActions(msg(), { ...env, touch: true }), ['reply', 'copy', 'speak', 'select', 'forward', 'move', 'copy-id']);
});

test('own message: no read-aloud', () => {
  assert.deepEqual(menuActions(msg({ direction: 'in' }), env), ['reply', 'copy', 'forward', 'move', 'copy-id']);
});

test('go to answer: own sent messages the assistant replied to, right after reply', () => {
  const own = msg({ direction: 'in' });
  assert.deepEqual(menuActions(own, { ...env, answers: 2 }), ['reply', 'answer', 'copy', 'forward', 'move', 'copy-id']);
  assert.ok(!menuActions(own, env).includes('answer'));
  assert.ok(!menuActions(own, { ...env, answers: 0 }).includes('answer'));
  // assistant and peer messages, and an unsent bubble, never offer it
  assert.ok(!menuActions(msg(), { ...env, answers: 1 }).includes('answer'));
  assert.ok(!menuActions(msg({ direction: 'in', kind: 'peer' }), { ...env, answers: 1 }).includes('answer'));
  assert.ok(!menuActions(msg({ id: -1, direction: 'in' }), { ...env, answers: 1 }).includes('answer'));
});

test('answers from the open tab and the hub merge once each, oldest first', () => {
  const local = [{ id: 20, thread_id: 3 }];
  const hub = [
    { id: 31, thread_id: 5 },
    { id: 20, thread_id: 3 },
  ];
  assert.deepEqual(mergeAnswers(local, hub), [
    { id: 20, thread_id: 3 },
    { id: 31, thread_id: 5 },
  ]);
  assert.deepEqual(mergeAnswers([], []), []);
});

test('go to answer opens the first reply, then cycles on the same message', () => {
  assert.equal(nextAnswer(null, 12, 3), 0);
  assert.equal(nextAnswer({ id: 12, i: 0 }, 12, 3), 1);
  assert.equal(nextAnswer({ id: 12, i: 2 }, 12, 3), 0);
  // another message starts at its first reply; a shrunk list still lands inside it
  assert.equal(nextAnswer({ id: 12, i: 1 }, 13, 3), 0);
  assert.equal(nextAnswer({ id: 12, i: 4 }, 12, 2), 1);
  assert.equal(nextAnswer({ id: 12, i: 0 }, 12, 0), 0);
});

test('peer messages are read aloud like assistant messages, both directions', () => {
  assert.ok(menuActions(msg({ direction: 'in', kind: 'peer' }), env).includes('speak'));
});

test('message with its own audio: no read-aloud', () => {
  assert.deepEqual(menuActions(msg({ audio_url: '/media/a.m4a' }), env), ['reply', 'copy', 'forward', 'move', 'copy-id']);
});

test('message in a thread: pin to it, after move (needs text and a real id)', () => {
  assert.deepEqual(menuActions(msg({ thread_id: 3 }), env), ['reply', 'copy', 'speak', 'forward', 'move', 'pin', 'copy-id']);
  assert.ok(!menuActions(msg({ thread_id: 3, html: '', text: '', images: ['/a.jpg'] }), env).includes('pin'));
  assert.ok(!menuActions(msg({ id: -1, thread_id: 3 }), env).includes('pin'));
  assert.ok(!menuActions(msg({ thread_id: null }), env).includes('pin'));
});

test('photo without caption: only reply, move and id', () => {
  const m = msg({ direction: 'in', kind: 'photo', html: '', text: '', images: ['/media/p.jpg'] });
  assert.deepEqual(menuActions(m, { ...env, touch: true }), ['reply', 'move', 'copy-id']);
});

test('voice note still transcribing: nothing to copy yet', () => {
  const m = msg({ direction: 'in', kind: 'voice', html: '', text: '', audio_url: '/media/v.webm' });
  assert.deepEqual(menuActions(m, env), ['reply', 'move', 'copy-id']);
});

test('unsent (optimistic) bubble: text actions only', () => {
  assert.deepEqual(menuActions(msg({ id: -1, direction: 'in' }), { ...env, touch: true }), ['copy', 'select']);
});

test('no other assistant or no tts: those items drop out', () => {
  assert.deepEqual(menuActions(msg(), { touch: false, tts: false, others: 0 }), ['reply', 'copy', 'move', 'copy-id']);
});

test('forward prefill quotes the source and keeps line breaks', () => {
  assert.equal(forwardText(msg({ html: 'a<br>b &amp; c' }), 'mac'), '[forwarded from mac #w12]\na\nb & c\n\n');
  assert.equal(forwardText(msg({ kind: 'peer', peer_ref: 3, html: 'hi' }), 'work'), '[forwarded from work #p3]\nhi\n\n');
});

test('popover stays inside the viewport', () => {
  assert.deepEqual(placeMenu(100, 100, 200, 240, 1280, 800), { left: 100, top: 100 });
  // right edge: shifts left
  assert.deepEqual(placeMenu(1200, 100, 200, 240, 1280, 800), { left: 1072, top: 100 });
  // bottom edge: opens above the pointer
  assert.deepEqual(placeMenu(100, 700, 200, 240, 1280, 800), { left: 100, top: 460 });
  // taller than the room above and below: pinned inside
  assert.deepEqual(placeMenu(5, 150, 200, 700, 390, 720), { left: 8, top: 8 });
});

test('long-press is cancelled by real movement only', () => {
  assert.equal(moved(3, 4), false);
  assert.equal(moved(0, 11), true);
  assert.equal(moved(8, 8), true);
});

test('prefs: defaults are every action on, in the default order', () => {
  assert.deepEqual(normalizePrefs([]), ACTIONS.map((action) => ({ action, on: true })));
  assert.deepEqual(applyPrefs(['reply', 'copy', 'copy-id'], []), ['reply', 'copy', 'copy-id']);
});

test('prefs: saved order wins, unknown and duplicate entries drop, new actions are appended on', () => {
  const saved = [
    { action: 'copy-id', on: true },
    { action: 'react', on: true },
    { action: 'reply', on: false },
    { action: 'copy-id', on: false },
  ];
  assert.deepEqual(
    normalizePrefs(saved).map((p) => `${p.action}:${p.on}`),
    ['copy-id:true', 'reply:false', 'answer:true', 'copy:true', 'speak:true', 'select:true', 'forward:true', 'move:true', 'pin:true', 'delete:true'],
  );
  assert.deepEqual(applyPrefs(['reply', 'copy', 'forward', 'copy-id'], saved), ['copy-id', 'copy', 'forward']);
});

test('prefs: everything off leaves an empty menu', () => {
  assert.deepEqual(applyPrefs(['reply', 'copy'], ACTIONS.map((action) => ({ action, on: false }))), []);
});

test('peerPreview folds the message to one line', () => {
  assert.equal(peerPreview(msg({ html: 'line one<br>line   two\n<b>three</b>' })), 'line one line two three');
  assert.equal(peerPreview(msg({ html: '', text: ' raw\n text ' })), 'raw text');
  assert.equal(peerPreview(msg({ html: '', text: '', images: ['/a.jpg'] })), '(photo)');
  assert.equal(peerPreview(msg({ html: '', text: '' })), '');
});

test('a subagent progress row can be deleted, other messages not', () => {
  const row = msg({ kind: 'notice', text: '⏳ tests pass', html: '⏳ tests pass', reply_to: 4 });
  assert.equal(menuActions(row, env).at(-1), 'delete');
  assert.ok(!menuActions(msg({ kind: 'notice', text: '📥 queued', html: '📥 queued' }), env).includes('delete'));
  assert.ok(!menuActions(msg({ direction: 'in' }), env).includes('delete'));
  assert.ok(!menuActions({ ...row, id: -1 }, env).includes('delete'));
});
