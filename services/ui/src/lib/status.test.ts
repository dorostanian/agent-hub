import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  actionOpen,
  answeredItem,
  arrived,
  bell,
  bellKeys,
  bellTabs,
  inBellTab,
  pickBellTab,
  bellTarget,
  bellTime,
  buttonState,
  canReply,
  cardKind,
  dueOf,
  dueTime,
  IDLE_STALE_MS,
  itemReplyBox,
  markWorkingOnStale,
  msgAnswered,
  needsYou,
  openKeys,
  repliedIds,
  workingOnCount,
  workingOnStale,
  workingOnTitle,
} from './status.ts';

test('waiting item buttons: idle, then sending/answered marks the choice', () => {
  const item = { text: 'VAT Q3', buttons: ['Paid', 'Later'], answer: null };
  assert.equal(buttonState(item, 'Paid', null), 'idle');
  assert.equal(buttonState(item, 'Paid', 'Paid'), 'chosen'); // in flight
  assert.equal(buttonState(item, 'Later', 'Paid'), 'dim');
  const done = { ...item, answer: 'Later' };
  assert.equal(buttonState(done, 'Later', null), 'chosen');
  assert.equal(buttonState(done, 'Paid', null), 'dim');
});

test('typed reply locks the item: buttons dim, no second reply box', () => {
  const item = { text: 'VAT Q3', buttons: ['Paid', 'Later'], answer: null, reply: null };
  assert.equal(canReply(item, null, false), true);
  assert.equal(canReply(item, null, true), false); // sending
  assert.equal(buttonState(item, 'Paid', null, true), 'dim');
  const done = { ...item, reply: 'paid via bunq' };
  assert.equal(canReply(done, null, false), false);
  assert.equal(buttonState(done, 'Paid', null), 'dim');
  assert.equal(canReply({ ...item, answer: 'Paid' }, null, false), false); // tapped
  assert.equal(canReply(item, 'Paid', false), false); // tap in flight
});

const item = (text: string, extra = {}) => ({ text, buttons: [], answer: null, ...extra });
const hosts = [
  { name: 'bmw', online: true, status_at: 't1', status_waiting: [item('Sign timesheet'), item('Old', { answer: 'Done' })] },
  { name: 'mondrio', online: false, status_at: null },
  { name: 'personal', online: true, status_at: 't2', status_waiting: [item('VAT Q3', { reply: 'paid' }), item('Rent')] },
];

test('needs you: every item across hosts, keeps each host index, counts only open ones', () => {
  const all = needsYou(hosts);
  assert.deepEqual(
    all.map((e) => [e.host, e.index, e.item.text, e.key]),
    [
      ['bmw', 0, 'Sign timesheet', 'bmw:t1:0'],
      ['bmw', 1, 'Old', 'bmw:t1:1'],
      ['personal', 0, 'VAT Q3', 'personal:t2:0'],
      ['personal', 1, 'Rent', 'personal:t2:1'],
    ],
  );
  assert.deepEqual(openKeys(all), ['bmw\nSign timesheet', 'personal\nRent']);
  assert.deepEqual(needsYou([]), []);
});

test('needs you: dismissed items leave the bell and the sidebar, the others keep their index', async () => {
  const { hostLine } = await import('./status.ts');
  const h = { name: 'bmw', online: true, status_at: 't1', status_waiting: [item('Sign timesheet', { dismissed: true }), item('Rent')] };
  assert.deepEqual(
    needsYou([h]).map((e) => [e.index, e.item.text, e.key]),
    [[1, 'Rent', 'bmw:t1:1']],
  );
  assert.deepEqual(openKeys(needsYou([h])), ['bmw\nRent']);
  assert.equal(hostLine({ status_html: '', status_waiting: h.status_waiting }, 'idle').text, 'Rent');
  const gone = { ...h, status_waiting: [item('Sign timesheet', { dismissed: true })] };
  assert.equal(hostLine({ status_html: '', status_waiting: gone.status_waiting }, 'idle').kind, 'state');
  assert.deepEqual(bell([gone]), []);
});

test('pulse only for a newly opened item, not on first load or when items go away', () => {
  const before = new Set(['bmw\nSign timesheet']);
  assert.equal(arrived(null, ['bmw\nSign timesheet']), false); // first load
  assert.equal(arrived(before, ['bmw\nSign timesheet']), false); // status resent
  assert.equal(arrived(before, []), false); // answered or removed
  assert.equal(arrived(before, ['bmw\nSign timesheet', 'personal\nRent']), true);
  // same text on another host is a different item
  assert.equal(arrived(before, ['personal\nSign timesheet']), true);
});

test('deadline written at the end of the text moves into the chip', () => {
  assert.deepEqual(dueOf(item('VAT Q3 €22,543 by 31 Oct')), { text: 'VAT Q3 €22,543', due: '31 Oct', over: false });
  assert.deepEqual(dueOf(item('Sign the lease, due Friday 17:00.')), { text: 'Sign the lease', due: 'Friday 17:00', over: false });
  assert.deepEqual(dueOf(item('Pay rent (before tomorrow)')), { text: 'Pay rent', due: 'tomorrow', over: false });
  assert.equal(dueOf(item('Approve payment, deadline: 2026-11-02')).due, '2026-11-02');
  assert.equal(dueOf(item('Call back by 5pm')).due, '5pm');
  // mid-text: chip shown, text kept whole; text that is only the deadline stays
  assert.deepEqual(dueOf(item('Reply by Nov 3 to keep the slot')), {
    text: 'Reply by Nov 3 to keep the slot',
    due: 'Nov 3',
    over: false,
  });
  assert.deepEqual(dueOf(item('Due today')), { text: 'Due today', due: 'today', over: false });
});

test('no deadline in ordinary words', () => {
  for (const t of ['Home bot: move to hub?', 'Grew by 12%', 'Standby mode on', 'Meet a friend', 'Paid by bunq', 'Stop by monitoring'])
    assert.equal(dueOf(item(t)).due, null, t);
});

test('due field wins: ISO dates formatted and flagged once past, other text as given', () => {
  const now = new Date(2026, 9, 29, 12, 0).getTime();
  const vat = item('VAT Q3 by 31 Oct');
  assert.deepEqual(dueOf({ ...vat, due: '2026-10-31' }, now), { text: 'VAT Q3 by 31 Oct', due: '31 Oct', over: false });
  assert.deepEqual(dueOf({ ...vat, due: '2026-10-29' }, now), { text: vat.text, due: '29 Oct', over: false }); // end of today
  assert.deepEqual(dueOf({ ...vat, due: '2026-10-28' }, now), { text: vat.text, due: '28 Oct', over: true });
  assert.deepEqual(dueOf({ ...vat, due: '2026-10-29T09:30' }, now), { text: vat.text, due: '29 Oct 09:30', over: true });
  assert.deepEqual(dueOf({ ...vat, due: '2027-01-05' }, now), { text: vat.text, due: '5 Jan 2027', over: false });
  assert.deepEqual(dueOf({ ...vat, due: ' Fri ' }, now), { text: vat.text, due: 'Fri', over: false });
  assert.deepEqual(dueOf({ ...vat, due: '2026-13-45' }, now), { text: vat.text, due: '2026-13-45', over: false });
  assert.equal(dueOf({ ...vat, due: '2026-10-29T11:00:00Z' }, now).over, new Date('2026-10-29T11:00:00Z').getTime() < now);
  assert.equal(dueOf({ ...vat, due: '2026-10-29Tnope' }, now).due, '2026-10-29Tnope');
});

test('working on: counts bullets under the heading until the next heading', () => {
  const card = (working: string) => `🛠 <b>Working on</b>\n${working}\n\n✅ <b>Done today</b>\n• shipped X\n• fixed Y`;
  // emoji prefix, <b> heading, "•" bullet lines
  assert.equal(workingOnCount(card('• PR #12 waiting on CI\n• release notes')), 2);
  // dash bullets, <br> line breaks, plain heading
  assert.equal(workingOnCount('Working on:<br>- deploy<br>Done today<br>- a'), 1);
  // list items
  assert.equal(workingOnCount('<b>Working on</b><ul><li>one</li><li>two</li></ul><b>Done</b>'), 2);
  // empty section: heading straight into the next one, or a non-bullet note
  assert.equal(workingOnCount(card('')), 0);
  assert.equal(workingOnCount(card('nothing right now')), 0);
  for (const idle of ['• Nothing active', '• Nothing running.', '• nothing at the moment', '• None']) {
    assert.equal(workingOnCount(card(idle)), 0, idle);
  }
  // missing section or no status
  assert.equal(workingOnCount('✅ <b>Done today</b>\n• shipped X'), 0);
  assert.equal(workingOnCount(''), 0);
  assert.equal(workingOnCount(null), 0);
});

test('working on title: first item without html or emoji, plus how many more', () => {
  const card = (working: string) => `🛠 <b>Working on</b>\n${working}\n\n✅ <b>Done today</b>\n• shipped X`;
  assert.deepEqual(workingOnTitle(card('• 🚀 <b>PR #12</b> waiting on CI\n• release notes\n• 3rd')), {
    title: 'PR #12 waiting on CI',
    more: 2,
  });
  assert.deepEqual(workingOnTitle('Working on:<br>- deploy &amp; verify ✅<br>Done today<br>- a'), { title: 'deploy & verify', more: 0 });
  assert.deepEqual(workingOnTitle('<b>Working on</b><ul><li>👨‍💻 fix <i>login</i></li></ul>'), { title: 'fix login', more: 0 });
  assert.deepEqual(workingOnTitle('Working on\n1. 🇳🇱 VAT &lt;Q3&gt;'), { title: 'VAT <Q3>', more: 0 });
  // nothing to show: emoji-only item, empty section, no status
  assert.equal(workingOnTitle(card('• 🔥')), null);
  assert.equal(workingOnTitle(card('')), null);
  assert.equal(workingOnTitle(null), null);
});

test('message items: reply box only when asked for, gone once answered', () => {
  const row = { text: 'VAT Q3', buttons: ['Snooze'], answer: null, reply: null, input: true };
  assert.equal(itemReplyBox(row, null, false), true);
  assert.equal(itemReplyBox({ ...row, input: false }, null, false), false);
  assert.equal(itemReplyBox({ text: 'x', buttons: [], answer: null }, null, false), false);
  assert.equal(itemReplyBox(row, 'Snooze', false), false); // tap in flight
  assert.equal(itemReplyBox({ ...row, answer: 'Snooze' }, null, false), false);
  assert.equal(itemReplyBox({ ...row, reply: 'paid' }, null, false), false);
  // same button states as the "Needs you" cards
  assert.equal(buttonState({ ...row, answer: 'Snooze' }, 'Snooze', null), 'chosen');
  assert.equal(buttonState({ ...row, reply: 'paid' }, 'Snooze', null), 'dim');
});

test('sidebar line: current step, what it waits on, last done, else the state', async () => {
  const { hostLine } = await import('./status.ts');
  const html = '<b>🛠 Working on</b>\n• Running hub tests for agent-hub#12\n• CI\n<b>✅ Done today</b>\n• Mail check\n• Deployed bunqer 🚀';
  const ask = { text: '⏳ Approve ASR payment', buttons: ['Paid'], answer: null };
  assert.deepEqual(hostLine({ status_html: html }, 'busy'), { kind: 'step', text: 'Running hub tests for agent-hub#12', more: 1 });
  assert.deepEqual(hostLine({ status_html: html, status_waiting: [ask] }, 'waiting'), { kind: 'waiting', text: 'Approve ASR payment', more: 0 });
  assert.equal(hostLine({ status_html: html }, 'waiting').text, 'Running hub tests for agent-hub#12');
  const idle = '<b>Done today</b>\n• Mail check\n• Deployed bunqer 🚀';
  assert.deepEqual(hostLine({ status_html: idle }, 'idle'), { kind: 'done', text: 'Deployed bunqer', more: 0 });
  assert.equal(hostLine({ status_html: idle, status_waiting: [{ ...ask, answer: 'Paid' }] }, 'idle').kind, 'done');
  assert.equal(hostLine({ status_html: '', status_waiting: [ask] }, 'idle').kind, 'waiting');
  assert.deepEqual(hostLine({ status_html: '' }, 'idle'), { kind: 'state', text: 'idle', more: 0 });
  assert.equal(hostLine({ status_html: html }, 'offline').kind, 'state');
  const long = hostLine({ status_html: `<b>Working on</b>\n• ${'x'.repeat(200)}` }, 'busy').text;
  assert.equal(long.length, 160);
  assert.ok(long.endsWith('…'));
});

test('sidebar line without a Working on item: subagents summed up, else the live activity (#w785, #w5078)', async () => {
  const { hostLine } = await import('./status.ts');
  const done = '✅ <b>Done today</b>\n• bunqer approvals redesign live';
  const agents = { active: [{ kind: 'scheduled', description: 'Hourly mail-watch' }, { kind: 'work', description: 'Build agent-hub battery stats' }, { description: 'Research VAT' }] };
  const two = { kind: 'step', text: 'Research VAT', more: 0, agents: 2 };
  assert.deepEqual(hostLine({ status_html: done, agents }, 'working'), two);
  const activity = { now: 'Running… · Bash(npm test)' };
  // the master's own tool line gives way to the subagent summary; without subagents it shows
  assert.deepEqual(hostLine({ status_html: done, agents, activity }, 'busy'), two);
  assert.deepEqual(hostLine({ status_html: done, activity }, 'busy'), { kind: 'step', text: 'Running… · Bash(npm test)', more: 0 });
  // the task cut to a few words; no task title: the count alone
  const long = { kind: 'work', description: 'Build agent-hub battery stats for the sidebar and header' };
  assert.deepEqual(hostLine({ status_html: done, agents: { active: [long] } }, 'working'), { kind: 'step', text: 'Build agent-hub battery stats for', more: 0, agents: 1 });
  assert.deepEqual(hostLine({ status_html: done, agents: { active: [{ kind: 'work' }] }, activity }, 'busy'), { kind: 'step', text: '', more: 0, agents: 1 });
  assert.deepEqual(hostLine({ status_html: done }, 'working'), { kind: 'state', text: 'working', more: 0 });
  // the live formats: emoji before or inside the bold heading, blank line between sections
  const bmw = '🛠 <b>Working on</b>\n• Waiting for CI on <a href="x">backend #600</a> (Wiz CVE fix)\n\n✅ <b>Done today</b>\n• Prod ALB';
  assert.equal(hostLine({ status_html: bmw }, 'waiting').text, 'Waiting for CI on backend #600 (Wiz CVE fix)');
  const mondrio = '<b>🛠 Working on</b>\n• Waiting on CI for #9683\n<b>✅ Done today</b>\n• Merged';
  assert.equal(hostLine({ status_html: mondrio }, 'working').text, 'Waiting on CI for #9683');
});

test('hostLine: a stale pinned step gives way to the live activity while busy', async () => {
  const { hostLine, PIN_FRESH_MS } = await import('./status.ts');
  const html = '<b>🛠 Working on</b>\n• Sidebar status lag\n• CI';
  const now = Date.parse('2026-10-29T14:30:00Z');
  const fresh = new Date(now - 60_000).toISOString();
  const stale = new Date(now - PIN_FRESH_MS - 1000).toISOString();
  const activity = { now: 'Running… · Bash(npm test)' };
  const agents = { active: [{ kind: 'work', description: 'Fix sidebar' }, { description: 'Research VAT' }] };
  // fresh pin wins, also over the live activity
  assert.deepEqual(hostLine({ status_html: html, status_at: fresh, activity }, 'busy', now), { kind: 'step', text: 'Sidebar status lag', more: 1 });
  // stale pin: the live activity, or the subagent summary
  assert.deepEqual(hostLine({ status_html: html, status_at: stale, activity }, 'busy', now), { kind: 'step', text: 'Running… · Bash(npm test)', more: 0 });
  assert.deepEqual(hostLine({ status_html: html, status_at: stale, agents }, 'working', now), { kind: 'step', text: 'Research VAT', more: 0, agents: 2 });
  // stale pin and nothing live: the pin still beats the bare state label
  assert.deepEqual(hostLine({ status_html: html, status_at: stale }, 'busy', now), { kind: 'step', text: 'Sidebar status lag', more: 1 });
  // the line turns over by itself once the pin ages, without a new status
  const h = { status_html: html, status_at: fresh, activity };
  assert.equal(hostLine(h, 'busy', now).text, 'Sidebar status lag');
  assert.equal(hostLine(h, 'busy', now + PIN_FRESH_MS).text, 'Running… · Bash(npm test)');
  // waiting (idle, nothing running) keeps the pin whatever its age
  assert.equal(hostLine({ status_html: html, status_at: stale }, 'waiting', now).text, 'Sidebar status lag');
});

const NOW = Date.parse('2026-10-29T12:00:00Z');
const act = (id: number, extra = {}) => ({ id, action: true, due: null, done_at: null, ...extra });

test('action open until done or past its deadline', () => {
  assert.equal(actionOpen(act(1), NOW), true);
  assert.equal(actionOpen(act(1, { due: '2026-10-29T13:00:00Z' }), NOW), true);
  assert.equal(actionOpen(act(1, { due: '2026-10-29T11:59:00Z' }), NOW), false);
  assert.equal(actionOpen(act(1, { done_at: '2026-10-29T11:00:00Z' }), NOW), false);
  assert.equal(actionOpen({ id: 1, buttons: [['Yes']] }, NOW), false); // inline question
});

test('bell: waiting items plus open actions, open first, soonest due first, no due last', () => {
  const hs = [
    {
      name: 'bmw',
      online: true,
      status_at: 't1',
      status_waiting: [item('Sign timesheet'), item('Old', { answer: 'Done' }), item('VAT', { due: '2026-10-30' })],
      actions: [act(5, { due: '2026-10-29T15:00:00Z' }), act(6, { due: '2026-10-29T10:00:00Z' })],
    },
    { name: 'personal', online: false, status_at: null, actions: [act(7), act(8, { done_at: 'x' })] },
  ];
  const all = bell(hs, NOW);
  assert.deepEqual(
    all.map((e) => (e.kind === 'action' ? e.msg.id : e.item.text)),
    [5, 'VAT', 'Sign timesheet', 7, 'Old'],
  );
  assert.deepEqual(bellKeys(all), ['#5', 'bmw\nVAT', 'bmw\nSign timesheet', '#7']);
  assert.equal(all.find((e) => e.kind === 'action' && e.msg.id === 7)?.online, false);
  assert.deepEqual(bell([], NOW), []);
});

test('bell target: an action jumps to itself (not the message it replies to), a waiting item only to a message ref', () => {
  const hs = [
    {
      name: 'bmw',
      online: true,
      status_at: 't1',
      status_waiting: [item('A', { ref: '1458' }), item('B', { ref: '#w12' }), item('C', { ref: 'hy-f' }), item('D')],
      actions: [act(5, { reply_to: 3 }), act(6)],
    },
  ];
  const by = Object.fromEntries(bell(hs, NOW).map((e) => [e.kind === 'action' ? e.msg.id : e.item.text, bellTarget(e)]));
  assert.deepEqual(by, { 5: 5, 6: 6, A: 1458, B: 12, C: null, D: null });
});

test('due time: ISO sorts, short text and none go last', () => {
  assert.equal(dueTime('2026-10-29T10:00:00Z'), Date.parse('2026-10-29T10:00:00Z'));
  assert.ok(dueTime('2026-10-30') < Infinity);
  assert.equal(dueTime('Fri'), Infinity);
  assert.equal(dueTime(null), Infinity);
});

test('card kind and answered state', () => {
  assert.equal(cardKind(act(1)), 'action');
  assert.equal(cardKind(act(1, { buttons: [['Ok']] })), 'action');
  assert.equal(cardKind({ id: 1, buttons: [['Ok']] }), 'question');
  assert.equal(cardKind({ id: 1, items: [item('A')] }), 'question');
  assert.equal(cardKind({ id: 1, buttons: [] }), 'plain');
  assert.equal(msgAnswered({ id: 1, buttons: [['Ok']] }, false), false);
  assert.equal(msgAnswered({ id: 1, answer: { type: 'button', value: 'Ok' } }, false), true);
  assert.equal(msgAnswered({ id: 1 }, true), true);
  assert.equal(msgAnswered({ id: 1, items: [item('A', { answer: 'Ok' }), item('B')] }, false), false);
  assert.equal(msgAnswered({ id: 1, items: [item('A', { answer: 'Ok' }), item('B', { reply: 'x' })] }, false), true);
  const list = [
    { id: 1, direction: 'out', kind: 'text' },
    { id: 2, direction: 'in', kind: 'button', reply_to: 1 },
    { id: 3, direction: 'in', kind: 'peer', reply_to: 9 },
    { id: 4, direction: 'out', kind: 'text', reply_to: 2 },
  ];
  assert.deepEqual([...repliedIds(list)], [1]);
  // an item answer replies to one item only: its message is not answered by it
  assert.deepEqual([...repliedIds([{ id: 5, direction: 'in', kind: 'item', reply_to: 1 }])], []);
});

test('answeredItem: an item answer quotes the one item it answers', () => {
  const quoted = { items: [item('VAT Q3', { answer: 'Paid' }), item('Dentist', { reply: 'done' }), item('Gym')] };
  assert.equal(answeredItem({ kind: 'item', text: 'Paid' }, quoted)?.text, 'VAT Q3');
  assert.equal(answeredItem({ kind: 'item_reply', text: 'done' }, quoted)?.text, 'Dentist');
  assert.equal(answeredItem({ kind: 'button', text: 'Paid' }, quoted), undefined);
  assert.equal(answeredItem({ kind: 'item', text: 'Paid' }, undefined), undefined);
  // two items with the same answer: the message is quoted instead
  const twice = { items: [item('A', { answer: 'Ok' }), item('B', { answer: 'Ok' })] };
  assert.equal(answeredItem({ kind: 'item', text: 'Ok' }, twice), undefined);
});

test('workingOnStale: idle with no activity, finished subagent or status update for 5 minutes', () => {
  const now = Date.parse('2026-10-29T12:00:00Z');
  const ago = (ms: number) => new Date(now - ms).toISOString();
  const old = { status_at: ago(IDLE_STALE_MS), activity: { last: { at: ago(10 * 60_000) } } };
  assert.equal(workingOnStale(old, 'idle', now), true);
  assert.equal(workingOnStale(old, 'busy', now), false);
  assert.equal(workingOnStale(old, 'waiting', now), false); // parked on CI keeps its line
  assert.equal(workingOnStale({ ...old, status_at: ago(60_000) }, 'idle', now), false);
  assert.equal(workingOnStale({ ...old, activity: { last: { at: ago(60_000) } } }, 'idle', now), false);
  assert.equal(workingOnStale({ ...old, agents: { finished: [{ last_at: ago(60_000) }] } }, 'idle', now), false);
  assert.equal(workingOnStale({ status_at: null }, 'idle', now), false); // no time known
});

test('markWorkingOnStale: greys the Working on line with a stale tag, rest untouched', () => {
  const inline = '🛠️ Working on: Teams triage<br>Done: #600 merged';
  const out = markWorkingOnStale(inline);
  assert.match(out, /^<span class="opacity-50" data-stale>🛠️ Working on: Teams triage<\/span><span [^>]+>stale<\/span><br>Done: #600 merged$/);

  const html = '<b>🛠 Working on</b>\n• PR #12 on CI\n\n• two\n<b>✅ Done today</b>\n• a';
  const marked = markWorkingOnStale(html);
  assert.equal(marked.match(/data-stale/g)?.length, 3); // heading + both bullets
  assert.ok(marked.endsWith('\n<b>✅ Done today</b>\n• a'));
  assert.equal(marked.replace(/<span[^>]*>stale<\/span>/, '').replace(/<\/?span[^>]*>/g, ''), html);

  assert.equal(markWorkingOnStale('<b>Done today</b>\n• a'), '<b>Done today</b>\n• a');
});

// What each surface renders from a host, as the components do: the sidebar line and its subagent
// count, the chat header pill and its chips, and the status line above the composer.
async function surfaces(h: Parameters<typeof import('./effort.ts').hostState>[0] & Record<string, unknown>, now: number) {
  const { hostState } = await import('./effort.ts');
  const { hostLine, pillLine, workAgents } = await import('./status.ts');
  const st = hostState(h);
  const line = hostLine(h as never, st, now);
  const chips = workAgents(h as { agents?: { active?: { kind?: string; description?: string }[] } }).map((a) => a.description);
  return {
    state: st,
    line,
    sidebar: { text: line.kind === 'state' ? st : line.text, count: workAgents(h).length },
    pill: pillLine(line, st)?.text ?? st,
    statusLine: line.kind === 'state' ? '' : line.text,
    chips,
  };
}

test('sidebar, header pill, chips and status line say the same thing (#w4018)', async () => {
  const now = Date.parse('2026-11-02T09:40:00Z');
  const pin = '🛠 <b>Working on</b>\n• #10127 MON-9964 escalation DMs: in merge queue\n• Release v0.107.0 (#9893)\n✅ <b>Done today</b>\n• #10117, #10119 merged';
  const agent = (description: string, kind = 'work') => ({ id: description.slice(0, 4), kind, description, last_at: '2026-11-02T09:40:35Z' });
  const last = { text: 'Actualizing… · Ran 1 shell command', at: '2026-11-02T09:39:35Z', kind: 'work' };

  // mondrio live: idle master, a subagent working, a pin from yesterday. Before: the sidebar said
  // the subagent task, the pill "working" and the status line "last: Actualizing…"
  const mondrio = await surfaces(
    {
      online: true,
      master_state: 'idle',
      status_html: pin,
      status_at: '2026-11-01T13:24:16Z',
      activity: { now: '', kind: 'work', last },
      agents: { active: [agent('Build run-now recurring agent demo')], finished: [] },
    },
    now,
  );
  assert.equal(mondrio.state, 'working');
  assert.equal(mondrio.sidebar.text, 'Build run-now recurring agent demo');
  assert.equal(mondrio.line.agents, 1);
  assert.equal(mondrio.pill, mondrio.sidebar.text);
  assert.equal(mondrio.statusLine, mondrio.sidebar.text);
  assert.deepEqual([mondrio.sidebar.count, mondrio.chips.length], [1, 1]);

  // busy master, no subagents, stale pin: all show the live step; no subagent count without chips
  const busy = await surfaces(
    { online: true, master_state: 'busy', status_html: pin, status_at: '2026-11-02T09:00:00Z', activity: { now: 'Running… · Bash(task test)', kind: 'work' }, agents: { active: [] } },
    now,
  );
  assert.deepEqual([busy.sidebar.text, busy.pill, busy.statusLine], Array(3).fill('Running… · Bash(task test)'));
  assert.deepEqual([busy.sidebar.count, busy.chips.length], [0, 0]);

  // fresh pin while busy: the pin everywhere, the pill no longer ignores its age
  const fresh = await surfaces(
    { online: true, master_state: 'busy', status_html: pin, status_at: '2026-11-02T09:38:00Z', activity: { now: 'Running… · Bash(task test)', kind: 'work' }, agents: { active: [] } },
    now,
  );
  assert.deepEqual([fresh.sidebar.text, fresh.pill, fresh.statusLine], Array(3).fill('#10127 MON-9964 escalation DMs: in merge queue'));
  assert.equal(fresh.line.more, 1);

  // master on a scheduled job while a subagent works: the real work leads, scheduled ones are no chips
  const sched = { now: 'Checking mail · Bash(gog gmail search)', kind: 'scheduled' };
  const mixed = await surfaces(
    { online: true, master_state: 'busy', status_html: '', activity: sched, agents: { active: [agent('Hourly mail-watch', 'scheduled'), agent('Fix status sync')] } },
    now,
  );
  assert.deepEqual([mixed.sidebar.text, mixed.pill, mixed.statusLine], Array(3).fill('Fix status sync'));
  assert.equal(mixed.line.agents, 1);
  assert.deepEqual([mixed.sidebar.count, mixed.chips], [1, ['Fix status sync']]);
  // busy master with two subagents (#w5078, #w5107): the pill said "Effecting… · Ran 1 shell
  // command" and flipped with every tool call; now the count (with a bot icon) and the newest
  // one's task in a few words
  const pair = await surfaces(
    {
      online: true,
      master_state: 'busy',
      status_html: pin,
      status_at: '2026-11-02T09:00:00Z',
      activity: { now: 'Effecting… · Ran 1 shell command', kind: 'work' },
      agents: { active: [agent('Rerender walkthrough video'), agent('Trigger and verify agent dev run')] },
    },
    now,
  );
  assert.deepEqual([pair.sidebar.text, pair.pill, pair.statusLine], Array(3).fill('Trigger and verify agent dev'));
  assert.deepEqual([pair.sidebar.count, pair.chips.length, pair.line.agents, pair.line.more], [2, 2, 2, 0]);
  // only the scheduled job: its step, marked as scheduled
  const onlySched = await surfaces({ online: true, master_state: 'busy', status_html: '', activity: sched, agents: { active: [] } }, now);
  assert.deepEqual(onlySched.line, { kind: 'step', text: 'Checking mail · Bash(gog gmail search)', more: 0, sched: true });
  assert.equal(onlySched.pill, onlySched.statusLine);

  // waiting with an open ask: the ask everywhere (the pill used to show the Working on item)
  const ask = { text: 'Approve release v0.107.0', buttons: ['Go'], answer: null };
  const waiting = await surfaces({ online: true, master_state: 'idle', status_html: pin, status_waiting: [ask], agents: { active: [] } }, now);
  assert.equal(waiting.state, 'waiting');
  assert.deepEqual([waiting.sidebar.text, waiting.pill, waiting.statusLine], Array(3).fill('Approve release v0.107.0'));

  // idle: the last Done item in the sidebar and the status line; the pill keeps the word
  const done = await surfaces(
    { online: true, master_state: 'idle', status_html: '✅ <b>Done today</b>\n• Deployed hub', activity: { now: '', last }, agents: { active: [] } },
    now,
  );
  assert.deepEqual([done.sidebar.text, done.statusLine, done.pill], ['Deployed hub', 'Deployed hub', 'idle']);
});

test('idle without a Done item: the newest finished subagent, else the last scheduled run, else the state', async () => {
  const { hostLine } = await import('./status.ts');
  const run = (description: string, kind = 'work') => ({ id: 'a1', kind, description });
  const finished = [run('Hourly mail-watch', 'scheduled'), run('Build battery stats'), run('Older task')];
  assert.deepEqual(hostLine({ status_html: '', agents: { finished } }, 'idle'), { kind: 'done', text: 'Build battery stats', more: 0 });
  assert.deepEqual(hostLine({ status_html: '', agents: { finished: [finished[0]] } }, 'idle'), { kind: 'done', text: 'Mail-watch', more: 0, sched: true });
  assert.deepEqual(hostLine({ status_html: '', agents: { finished: [] } }, 'idle'), { kind: 'state', text: 'idle', more: 0 });
  // a Done item still wins
  assert.equal(hostLine({ status_html: '<b>Done today</b>\n• Deployed hub', agents: { finished } }, 'idle').text, 'Deployed hub');
});

test('state dot: one color per state for the sidebar and the status line', async () => {
  const { stateDot } = await import('./status.ts');
  assert.deepEqual(
    ['busy', 'working', 'compacting', 'idle', 'waiting', 'offline', 'unknown'].map(stateDot),
    ['bg-busy', 'bg-busy', 'bg-compact', 'bg-idle', 'bg-mute/60', 'bg-line', 'bg-mute/60'],
  );
});

test('status card while subagents run: goal and tasks, never an older Idle pin (#w5196)', async () => {
  const { inFlight } = await import('./status.ts');
  const agent = (description: string, started_at: string, kind = 'work') => ({ kind, description, started_at });
  const active = [
    agent('Hourly mail-watch', '2026-11-02T15:30:00Z', 'scheduled'),
    agent('Push wave 2 PRs', '2026-11-02T15:50:00Z'),
    agent('Rebase and retarget wave 2 PRs onto develop', '2026-11-02T16:22:00Z'),
  ];
  const tasks = ['Push wave 2 PRs', 'Rebase and retarget wave 2'];
  // mondrio live: the pin said "Idle" at 12:49, two subagents started after 16:00
  assert.deepEqual(inFlight({ status_html: 'Idle', status_at: '2026-11-02T11:49:00Z', agents: { active } }), { goal: [], count: 2, tasks });
  // a pin written just before the work started: its Working on items are the goal
  const pin = '<b>🛠 Working on</b>\n• Ship wave 2 of the MON-99 PRs\n<b>✅ Done today</b>\n• #10170 merged';
  assert.deepEqual(inFlight({ status_html: pin, status_at: '2026-11-02T15:47:00Z', agents: { active } }).goal, ['Ship wave 2 of the MON-99 PRs']);
  assert.deepEqual(inFlight({ status_html: pin, status_at: '2026-11-02T16:30:00Z', agents: { active } }).goal, ['Ship wave 2 of the MON-99 PRs']);
  // the same pin from long before the work: not the goal
  assert.deepEqual(inFlight({ status_html: pin, status_at: '2026-11-02T09:00:00Z', agents: { active } }).goal, []);
  // nothing running (or only scheduled jobs): the pin as is
  assert.equal(inFlight({ status_html: 'Idle', agents: { active: [active[0]] } }), null);
  assert.equal(inFlight({ status_html: 'Idle' }), null);
});

test('bell tabs: one per assistant with cards, sorted, open count; answered items count 0', () => {
  const hs = [
    { name: 'personal', online: true, status_at: 't2', actions: [act(7), act(9)] },
    { name: 'bmw', online: true, status_at: 't1', status_waiting: [item('Old', { answer: 'Done' })], actions: [act(5)] },
    { name: 'mondrio', online: true, status_at: 't3', status_waiting: [item('Done', { answer: 'Yes' })] },
    { name: 'idle', online: true, status_at: null },
  ];
  const all = bell(hs, NOW);
  assert.deepEqual(bellTabs(all), [
    { host: 'bmw', open: 1 },
    { host: 'mondrio', open: 0 },
    { host: 'personal', open: 2 },
  ]);
  assert.deepEqual(bellTabs([]), []);
  assert.deepEqual(
    inBellTab(all, 'personal').map((e) => (e.kind === 'action' ? e.msg.id : e.item.text)),
    [7, 9],
  );
  assert.equal(inBellTab(all, 'all').length, all.length);
});

test('bell tab pick: saved tab while it has cards, else all', () => {
  const tabs = [{ host: 'bmw', open: 1 }];
  assert.equal(pickBellTab('bmw', tabs), 'bmw');
  assert.equal(pickBellTab('personal', tabs), 'all');
  assert.equal(pickBellTab(null, tabs), 'all');
  assert.equal(pickBellTab('all', tabs), 'all');
});

test('bell time: an action shows its message time, a waiting item its status time', () => {
  const hs = [
    { name: 'bmw', online: true, status_at: '2026-11-04T09:15:00Z', status_waiting: [item('Sign')], actions: [act(5, { created_at: '2026-11-04T08:00:00Z' })] },
    { name: 'idle', online: true, status_at: null, status_waiting: [item('No time')], actions: [act(6)] },
  ];
  const at = Object.fromEntries(bell(hs, NOW).map((e) => [e.key, bellTime(e)]));
  assert.deepEqual(at, { 'bmw:2026-11-04T09:15:00Z:0': '2026-11-04T09:15:00Z', a5: '2026-11-04T08:00:00Z', 'idle:null:0': null, a6: null });
});
