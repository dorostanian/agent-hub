import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bumpThread, cleanTitle, deleteNote, dropMessages, groupNote, groupPlan, groupTarget, defaultView, hasNew, inboxFirst, inView, isInboxShortcut, mergeNote, mergeTargets, movePin, parseView, pinCount, sortThreads, summaryOf, threadRefTarget, viewQuery } from './threads.ts';
import type { Thread } from './types.ts';

const thread = (over: Partial<Thread> = {}): Thread => ({
  id: 3,
  title: 'Tax return',
  created_at: '2026-10-29T10:00:00Z',
  last_at: '2026-10-29T10:00:00Z',
  last_id: null,
  last_out_id: null,
  count: 0,
  ...over,
});

test('inView: All shows everything (also messages in no thread), a thread only its own', () => {
  assert.equal(inView({ thread_id: 3 }, 'all'), true);
  assert.equal(inView({ thread_id: null }, 'all'), true);
  assert.equal(inView({}, 'all'), true);
  assert.equal(inView({ thread_id: 3 }, 3), true);
  assert.equal(inView({ thread_id: 4 }, 3), false);
  assert.equal(inView({ thread_id: null }, 3), false);
});

test('viewQuery: nothing for All, the id for a thread', () => {
  assert.equal(viewQuery('all'), '');
  assert.equal(viewQuery(12), '&thread=12');
});

test('sortThreads: latest activity first, newer id breaks ties, input untouched', () => {
  const a = thread({ id: 1, last_at: '2026-10-29T09:00:00Z' });
  const b = thread({ id: 2, last_at: '2026-10-30T08:00:00Z' });
  const c = thread({ id: 4, last_at: '2026-10-29T09:00:00Z' });
  const d = thread({ id: 5, count: 9, last_at: '2026-10-28T09:00:00Z' });
  const e = thread({ id: 6, last_at: '2026-10-29T10:00:00+01:00' }); // = 09:00Z, other offset
  const list = [a, b, c, d, e];
  assert.deepEqual(sortThreads(list).map((t) => t.id), [2, 6, 4, 1, 5]);
  assert.deepEqual(list.map((t) => t.id), [1, 2, 4, 5, 6]);
});

test('cleanTitle: one line, brackets become parentheses, at most 60 characters', () => {
  assert.equal(cleanTitle('  Car \n lease\t2027 '), 'Car lease 2027');
  assert.equal(cleanTitle('[urgent] VAT]'), '(urgent) VAT)');
  assert.equal(cleanTitle('x'.repeat(80)).length, 60);
  assert.equal(cleanTitle('🚗'.repeat(70)), '🚗'.repeat(60));
  assert.equal(cleanTitle(' \n '), '');
});

test('hasNew: assistant messages past what this device saw in the tab', () => {
  assert.equal(hasNew(thread({ last_out_id: 20 }), 15, 30), true);
  assert.equal(hasNew(thread({ last_out_id: 20 }), 20, 0), false);
  // never opened here: the host's read marker decides
  assert.equal(hasNew(thread({ last_out_id: 20 }), undefined, 25), false);
  assert.equal(hasNew(thread({ last_out_id: 20 }), undefined, 10), true);
  assert.equal(hasNew(thread(), undefined, 0), false);
});

test('parseView: saved tab, All when missing, unreadable or the old Unsorted tab', () => {
  assert.equal(parseView(null), 'all');
  assert.equal(parseView('all'), 'all');
  assert.equal(parseView('unsorted'), 'all');
  assert.equal(parseView('7'), 7);
  assert.equal(parseView('0'), 'all');
  assert.equal(parseView('x'), 'all');
});

test('bumpThread: a new message moves the stats, an update or a moved older message does not', () => {
  const t = thread({ last_id: 10, last_out_id: 9, count: 4 });
  const out = bumpThread(t, { id: 12, direction: 'out', created_at: '2026-10-30T09:00:00Z' });
  assert.deepEqual(out, { ...t, last_id: 12, last_out_id: 12, last_at: '2026-10-30T09:00:00Z', count: 5 });
  const mine = bumpThread(t, { id: 13, direction: 'in', created_at: '2026-10-30T09:01:00Z' });
  assert.equal(mine.last_out_id, 9);
  assert.equal(mine.last_id, 13);
  assert.equal(bumpThread(t, { id: 10, direction: 'out', created_at: '2026-10-30T09:00:00Z' }), t);
  assert.equal(bumpThread(t, { id: 5, direction: 'out', created_at: '2026-10-28T09:00:00Z' }), t);
});

test('mergeTargets: every other thread, in strip order', () => {
  const list = [thread({ id: 5, title: 'Hub' }), thread(), thread({ id: 9, title: 'Car' })];
  assert.deepEqual(mergeTargets(list, 3).map((t) => t.id), [5, 9]);
  assert.deepEqual(mergeTargets([thread()], 3), []);
  assert.deepEqual(mergeTargets(list, [3, 5]).map((t) => t.id), [9]);
});

test('mergeNote names both threads and the message count', () => {
  assert.equal(
    mergeNote([thread({ count: 4 })], { title: 'Car lease' }),
    '4 messages move from "Tax return" into "Car lease", "Tax return" is removed.',
  );
  assert.match(mergeNote([thread({ count: 1 })], { title: 'Car' }), /^1 message moves from/);
  assert.equal(
    mergeNote([thread({ count: 2 }), thread({ title: 'Car', count: 1 })], { title: 'Hub' }),
    '3 messages move from "Tax return", "Car" into "Hub", "Tax return", "Car" are removed.',
  );
});

test('groupTarget: the thread with that name, ignoring case and extra spaces', () => {
  const list = [thread({ id: 5, title: 'Jira tickets' }), thread()];
  assert.equal(groupTarget(list, '  jira   TICKETS ')?.id, 5);
  assert.equal(groupTarget(list, 'Jira'), undefined);
  assert.equal(groupTarget(list, '  '), undefined);
});

test('groupPlan: the target stays, a merge needs a name and two threads', () => {
  const jira = thread({ id: 5, title: 'Jira tickets' });
  const beta = thread({ id: 6, title: 'Betabrain Jira tickets' });
  const car = thread({ id: 7, title: 'Car' });
  const list = [jira, beta, car];
  const into = groupPlan([jira, beta], 'jira tickets', list);
  assert.deepEqual([into.sources.map((t) => t.id), into.target?.id, into.ok], [[6], 5, true]);
  const fresh = groupPlan([jira, beta], 'Jira', list);
  assert.deepEqual([fresh.sources.map((t) => t.id), fresh.target, fresh.ok], [[5, 6], undefined, true]);
  // one thread into a new name is a rename, into another thread a merge
  assert.equal(groupPlan([beta], 'Jira', list).ok, false);
  assert.equal(groupPlan([beta], 'Car', list).ok, true);
  // nothing picked, only the target, or no name
  assert.equal(groupPlan([], 'Jira', list).ok, false);
  assert.equal(groupPlan([jira], 'Jira tickets', list).ok, false);
  assert.equal(groupPlan([jira, beta], ' ', list).ok, false);
});

test('groupNote says what moves and whether the thread is new', () => {
  const a = thread({ title: 'Home and car', count: 3 });
  const b = thread({ title: 'Home dashboard', count: 2 });
  assert.equal(
    groupNote([a, b], ' Home ', undefined),
    '5 messages move from "Home and car", "Home dashboard" into "Home", "Home and car", "Home dashboard" are removed. "Home" is a new thread.',
  );
  assert.equal(groupNote([b], 'home and car', a), '2 messages move from "Home dashboard" into "Home and car", "Home dashboard" is removed.');
});

test('deleteNote names the thread and its message count', () => {
  assert.equal(deleteNote(thread()), '"Tax return" has no messages.');
  assert.match(deleteNote(thread({ count: 1 })), /^"Tax return" has 1 message\. Delete it with the thread, or keep it in the Inbox\. /);
  assert.equal(
    deleteNote(thread({ count: 12 })),
    '"Tax return" has 12 messages. Delete them with the thread, or keep them in the Inbox. Deleted messages and their files cannot be restored.',
  );
});

test('dropMessages removes the deleted ids and keeps the list when none are in it', () => {
  const list = [{ id: 1 }, { id: 2 }, { id: 3 }];
  assert.deepEqual(dropMessages(list, [2, 9]), [{ id: 1 }, { id: 3 }]);
  assert.equal(dropMessages(list, [7, 8]), list);
  assert.deepEqual(dropMessages(list, [1, 2, 3]), []);
});

test('isInboxShortcut: Cmd or Ctrl + A outside text fields only', () => {
  const key = (over: Partial<KeyboardEvent> = {}) => ({ key: 'a', metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, ...over });
  assert.equal(isInboxShortcut(key({ metaKey: true }), false), true);
  assert.equal(isInboxShortcut(key({ ctrlKey: true, key: 'A' }), false), true);
  assert.equal(isInboxShortcut(key({ metaKey: true }), true), false);
  assert.equal(isInboxShortcut(key(), false), false);
  assert.equal(isInboxShortcut(key({ metaKey: true, shiftKey: true }), false), false);
  assert.equal(isInboxShortcut(key({ metaKey: true, key: 'k' }), false), false);
});

test('strip order: Inbox, then latest message first; unread or pins do not move a thread', () => {
  const list = [
    thread({ id: 1, last_at: '2026-10-29T09:00:00Z', last_out_id: 99, pins: [{ id: 1 }] as Thread['pins'] }),
    thread({ id: 2, last_at: '2026-10-30T09:00:00Z' }),
    thread({ id: 3, last_at: '2026-10-28T09:00:00Z', inbox: true }),
  ];
  assert.deepEqual(inboxFirst(sortThreads(list)).map((t) => t.id), [3, 2, 1]);
});

test('movePin: one pin to a new place, the rest keep their order; out of range clamps or is a no-op', () => {
  const ids = [7, 8, 9];
  assert.deepEqual(movePin(ids, 2, 0), [9, 7, 8]);
  assert.deepEqual(movePin(ids, 0, 1), [8, 7, 9]);
  assert.deepEqual(movePin(ids, 1, 2), [7, 9, 8]);
  assert.deepEqual(movePin(ids, 0, 9), [8, 9, 7]);
  assert.deepEqual(movePin(ids, 2, -1), [9, 7, 8]);
  assert.deepEqual(movePin(ids, 5, 0), ids);
  assert.deepEqual(ids, [7, 8, 9]);
});

test('pinCount: singular and plural', () => {
  assert.equal(pinCount(1), '1 pin');
  assert.equal(pinCount(3), '3 pins');
});

test('summary: text and time, none when empty or no thread', () => {
  assert.deepEqual(summaryOf({ summary: ' Lease signed. ', summary_at: '2026-11-04T10:30:00Z' }), {
    text: 'Lease signed.',
    at: '2026-11-04T10:30:00Z',
  });
  assert.deepEqual(summaryOf({ summary: 'x' }), { text: 'x', at: null });
  assert.equal(summaryOf({ summary: '  ', summary_at: null }), null);
  assert.equal(summaryOf({}), null);
  assert.equal(summaryOf(undefined), null);
});

test('defaultView: the Inbox, else the first thread, else no tab yet', () => {
  assert.equal(defaultView([{ id: 4 }, { id: 9, inbox: true }]), 9);
  assert.equal(defaultView([{ id: 4 }, { id: 9 }]), 4);
  assert.equal(defaultView([]), 'all');
});

test('inboxFirst: the Inbox leads the strip, the rest keep their order', () => {
  const ids = (ts: { id: number; inbox?: boolean }[]) => inboxFirst(ts).map((t) => t.id);
  assert.deepEqual(ids([{ id: 1 }, { id: 2, inbox: true }, { id: 3 }]), [2, 1, 3]);
  assert.deepEqual(ids([{ id: 1 }, { id: 3 }]), [1, 3]);
});

test('threadRefTarget: another tab opens it, the open tab goes to its latest message', () => {
  const msgs = [{ id: 10 }, { id: 12 }];
  assert.deepEqual(threadRefTarget(4, 41, msgs), { view: 41 });
  assert.deepEqual(threadRefTarget('all', 41, msgs), { view: 41 });
  assert.deepEqual(threadRefTarget(41, 41, msgs), { msg: 12 });
  assert.equal(threadRefTarget(41, 41, []), null);
});
