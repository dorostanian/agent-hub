import { api, type RootRequest, type Run } from './api';
import { auth, checkAuth, type AccessRequest } from './auth.svelte';
import type { Effort } from './effort';
import { loadMenuPrefs, setMenuPrefs } from './menu.svelte';
import { onHostInfo, onPeers, panel } from './settings.svelte';
import { deviceId, resyncPush } from './push';
import { shouldToast, withMute } from './notify';
import { playBlip, shouldPlay, soundOn, unlockAudio } from './sound';
import { bumpThread, cleanTitle, defaultView, dropMessages, inView, parseView, sortThreads, threadRefTarget } from './threads';
import { hitView } from './search';
import { hostLabel, loadSidebarHidden, saveSidebarHidden } from './sidebar';
import { loadChecklistShown, saveChecklistShown } from './checklist';
import { loadAgentListHidden, loadFilter, onWork, saveAgentListHidden, saveFilter, selectedAgent, type RowFilter } from './rowfilter';
import type { RowDelete } from './rowdelete';
import { emptyNav, step, visit, type Nav, type Place } from './history';
import { plain } from './util';
import { dropHost } from './removehost';
import { bundleOf, isNewBuild } from './build';
import type { Ref, RefOpts } from './links';
import type { AppLink, ChecklistStatus, Command, Host, Msg, Thread, View } from './types';

const ls = {
  get: (k: string) => {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set: (k: string, v: string) => {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* private mode */
    }
  },
};

export const store = $state({
  hosts: [] as Host[],
  links: [] as AppLink[],
  current: ls.get('host') as string | null,
  // the open tab's messages only (see `view`)
  messages: {} as Record<string, Msg[]>,
  hasMore: {} as Record<string, boolean>,
  // a tab's first page is on its way (no empty-state text meanwhile)
  loading: {} as Record<string, boolean>,
  // an older page is on its way (a spinner in place of Load older)
  older: {} as Record<string, boolean>,
  threads: {} as Record<string, Thread[]>,
  // open tab per host, kept per device; read it with viewOf()
  view: {} as Record<string, View>,
  // per host: highest assistant message id this device saw in each thread tab (the tab dot)
  seen: {} as Record<string, Record<number, number>>,
  replyTo: null as Msg | null,
  connected: false,
  ready: false, // the first hosts, threads and messages are in (the page load spinner goes)
  me: null as { login: string | null; name: string | null } | null,
  sidebar: false,
  sidebarHidden: loadSidebarHidden(), // desktop sidebar collapsed (phones use the drawer)
  checklistShown: loadChecklistShown(), // desktop: a thread's checklist panel on the right
  checklistSheet: false, // phones: the checklist sheet is open
  palette: null as null | 'all' | 'commands',
  search: false, // message search overlay (current assistant)
  help: false,
  settings: false,
  agent: null as string | null,
  // in-thread filter picks this session, per `host|view` (read with filterOf)
  rowFilter: {} as Record<string, RowFilter>,
  agentList: false, // phones: the thread's agent list drawer is open
  agentListHidden: loadAgentListHidden(), // desktop: the thread's agent list collapsed to a rail
  // subagent rows waiting for a yes in the delete dialog (one row or all of one agent)
  rowDelete: null as RowDelete | null,
  // "Needs you" popup: open when set, placed under its top-bar button
  needs: null as null | { top: number; right: number },
  now: Date.now(),
  minute: Date.now(), // store.now, but changes once a minute (relative times)
  toast: '',
  muted: [] as string[], // hosts silenced on every device: no push, toast or sound
  hidden: [] as string[], // hosts left out of the sidebar on every device
  showHidden: false, // sidebar lists the hidden hosts too
  requests: [] as AccessRequest[], // new devices and nodes waiting for approval
  rootRequests: [] as RootRequest[], // root helper commands waiting for a yes with the PIN
  dark: typeof document !== 'undefined' && document.documentElement.classList.contains('dark'),
});

setInterval(() => {
  store.now = Date.now();
  if (Math.floor(store.now / 60_000) !== Math.floor(store.minute / 60_000)) store.minute = store.now;
}, 1000);

export const currentHost = () => store.hosts.find((h) => h.name === store.current) ?? null;
/** The name shown for a host: its rename from the app, else the routing name. */
export const labelOf = (name: string) => {
  const h = store.hosts.find((x) => x.name === name);
  return h ? hostLabel(h) : name;
};
/** Hosts in the sidebar, in order (also what Cmd+1..9 picks). */
export const sidebarHosts = () => store.hosts.filter((h) => store.showHidden || !store.hidden.includes(h.name));
export const isTouch = () => matchMedia('(pointer: coarse)').matches;

export function toast(text: string) {
  store.toast = text;
  setTimeout(() => store.toast === text && (store.toast = ''), 3000);
}

export function toggleAgentList() {
  store.agentListHidden = !store.agentListHidden;
  saveAgentListHidden(store.agentListHidden);
}

export function toggleSidebar() {
  store.sidebarHidden = !store.sidebarHidden;
  saveSidebarHidden(store.sidebarHidden);
}

/** The checklist button: the side panel on desktop (remembered), a sheet on phones. */
export function toggleChecklist() {
  if (matchMedia('(min-width: 768px)').matches) {
    store.checklistShown = !store.checklistShown;
    saveChecklistShown(store.checklistShown);
  } else store.checklistSheet = !store.checklistSheet;
}

export function toggleTheme() {
  store.dark = !store.dark;
  document.documentElement.classList.toggle('dark', store.dark);
  ls.set('theme', store.dark ? 'dark' : 'light');
}

const order = (m: Msg) => (m.id < 0 ? 1e12 - m.id : m.id);

// the picked tab; none picked (or an old All tab): the host's Inbox, else its first thread
const pickedView = (host: string): View => store.view[host] ?? parseView(ls.get(`view:${host}`));
export const inboxView = (host: string): View => defaultView(store.threads[host] ?? []);
export const viewOf = (host: string): View => {
  const v = pickedView(host);
  return v === 'all' ? inboxView(host) : v;
};
const threadOf = (host: string) => {
  const v = viewOf(host);
  return typeof v === 'number' ? v : null;
};
export const threadTitle = (host: string, id: number | null | undefined) =>
  id ? store.threads[host]?.find((t) => t.id === id)?.title : 'Inbox';

export function seenOf(host: string): Record<number, number> {
  if (store.seen[host]) return store.seen[host];
  try {
    return JSON.parse(ls.get(`seen:${host}`) ?? '{}') ?? {};
  } catch {
    return {};
  }
}

/** The open tab was looked at up to message `last`: its threads' dots go (All covers every thread). */
function markSeen(host: string, last: number) {
  const view = viewOf(host);
  if (!last) return;
  const seen = { ...seenOf(host) };
  let changed = false;
  for (const t of store.threads[host] ?? []) {
    const upto = Math.min(t.last_out_id ?? 0, last);
    if ((view === 'all' || view === t.id) && upto > (seen[t.id] ?? 0)) {
      seen[t.id] = upto;
      changed = true;
    }
  }
  if (!changed) return;
  store.seen[host] = seen;
  ls.set(`seen:${host}`, JSON.stringify(seen));
}

/** A host removed from the hub (here or on another device): gone from the list and views. */
function onHostRemoved(name: string) {
  const next = dropHost(store.hosts, name, store.current);
  store.hosts = next.hosts;
  delete store.messages[name];
  delete store.threads[name];
  if (panel.host === name) panel.host = next.hosts[0]?.name ?? null;
  if (next.current !== store.current) {
    if (next.current) select(next.current);
    else store.current = null;
  }
}

export async function removeHost(name: string, force: boolean): Promise<boolean> {
  try {
    await api.removeHost(name, force);
  } catch (e) {
    toast(`Remove failed: ${e}`);
    return false;
  }
  onHostRemoved(name);
  toast(`${name} removed from the hub`);
  return true;
}

function upsertHost(h: Host) {
  const i = store.hosts.findIndex((x) => x.name === h.name);
  if (i < 0) {
    store.hosts.push(h);
    store.hosts.sort((a, b) => a.name.localeCompare(b.name));
  } else store.hosts[i] = h;
}

let maxSeen = 0;
function announce(m: Msg) {
  const fresh = m.id > maxSeen && Date.now() - new Date(m.created_at).getTime() < 30_000;
  maxSeen = Math.max(maxSeen, m.id);
  // a desktop window behind others is still "visible": count it only while focused
  const visible = document.visibilityState === 'visible' && document.hasFocus();
  const muted = store.muted.includes(m.host) || !!store.threads[m.host]?.find((t) => t.id === m.thread_id)?.muted;
  if (shouldPlay({ direction: m.direction, kind: m.kind, live: true, fresh, visible, enabled: soundOn(m.host) && !muted })) playBlip();
  if (shouldToast({ direction: m.direction, kind: m.kind, host: m.host, current: store.current, fresh, visible, muted })) toast(`${labelOf(m.host)}: ${plain(m.html).slice(0, 90)}`);
}

// the user's own message the assistant just sorted away, waiting for its new thread's title
let movedAway: { host: string; thread: number } | null = null;
// a move or delete from this device: it says so itself, so leaving messages stay quiet
let movingHere = false;
const movedHere = () => setTimeout(() => (movingHere = false), 1500);

function movedToast(host: string, thread: number | null | undefined) {
  const title = threadTitle(host, thread);
  movedAway = title || !thread ? null : { host, thread };
  if (title) toast(`Moved to ${title}`);
}

function upsertMsg(m: Msg) {
  const threads = store.threads[m.host];
  const ti = m.thread_id && m.id > 0 && threads ? threads.findIndex((t) => t.id === m.thread_id) : -1;
  if (threads && ti >= 0) {
    const next = bumpThread(threads[ti], m);
    if (next !== threads[ti]) store.threads[m.host] = sortThreads(threads.map((t, j) => (j === ti ? next : t)));
  }
  // the bell's copy of an action follows it, so an item answered there shows as answered
  const acts = store.hosts.find((h) => h.name === m.host)?.actions;
  const ai = acts?.findIndex((x) => x.id === m.id) ?? -1;
  if (acts && ai >= 0) acts[ai] = m;
  const list = store.messages[m.host];
  if (!list) return;
  const i = list.findIndex((x) => x.id === m.id);
  if (!inView(m, viewOf(m.host))) {
    // left the open tab: sorted by the assistant, or moved on another device
    if (i < 0) return;
    list.splice(i, 1);
    const own = m.direction === 'in' && m.kind !== 'peer';
    const recent = Date.now() - new Date(m.created_at).getTime() < 10 * 60_000;
    if (own && recent && m.host === store.current && !movingHere) movedToast(m.host, m.thread_id);
    return;
  }
  if (i >= 0) list[i] = m;
  else {
    list.push(m);
    list.sort((a, b) => order(a) - order(b));
  }
  if (m.host === store.current && m.direction === 'out') markReadSoon();
}

let readTimer: ReturnType<typeof setTimeout> | undefined;
export function markReadSoon() {
  clearTimeout(readTimer);
  readTimer = setTimeout(() => {
    const h = currentHost();
    if (!h || document.visibilityState !== 'visible') return;
    const last = Math.max(0, ...(store.messages[h.name] ?? []).map((m) => m.id));
    markSeen(h.name, last);
    if (last > h.last_read_id) api.read(h.name, last).catch(() => {});
  }, 300);
}

/** The open tab's newest page, or (older) the page before what is loaded. */
export async function loadMessages(name: string, older = false) {
  // no tab picked yet: the threads first, so the list loads for the Inbox, not every message
  if (pickedView(name) === 'all' && !store.threads[name]) await loadThreads(name).catch(() => {});
  const view = viewOf(name);
  const list = store.messages[name];
  const before = older && list?.length ? list.find((m) => m.id > 0)?.id : undefined;
  if (older) store.older[name] = true;
  else store.loading[name] = true;
  try {
    const rows = await api.messages(name, before, view);
    // another tab was opened meanwhile: its own load fills the list
    if (viewOf(name) !== view) return;
    store.hasMore[name] = rows.length >= 150;
    store.messages[name] = older && list ? [...rows, ...list] : rows;
    maxSeen = Math.max(maxSeen, ...rows.map((m) => m.id));
    markReadSoon();
  } finally {
    if (older) store.older[name] = false;
    else if (viewOf(name) === view) store.loading[name] = false;
  }
}

export async function loadThreads(name: string) {
  const threads = await api.threads(name);
  setThreads(name, threads);
}

function setThreads(host: string, threads: Thread[]) {
  store.threads[host] = sortThreads(threads);
  const v = viewOf(host);
  // the open thread was deleted: back to the Inbox
  if (typeof v === 'number' && !threads.some((t) => t.id === v)) setView(host, inboxView(host));
  if (movedAway?.host === host) movedToast(host, movedAway.thread);
}

// back/forward (⌘/Ctrl + [ and ]): every assistant or tab the user opens is a stop
let nav: Nav = emptyNav();
let stepping = false;
function track(to: Place) {
  if (stepping) return;
  // where we are first, so the very first switch can be undone too
  if (store.current) nav = visit(nav, { host: store.current, view: viewOf(store.current) });
  nav = visit(nav, to);
}

/** Back (-1) or forward (1) through the assistants and tabs opened, over ones that are gone. */
export function goHistory(dir: -1 | 1) {
  const exists = (p: Place) => {
    if (!store.hosts.some((h) => h.name === p.host)) return false;
    const threads = store.threads[p.host];
    return typeof p.view !== 'number' || !threads || threads.some((t) => t.id === p.view);
  };
  const next = step(nav, dir, exists);
  if (!next) return;
  nav = next;
  const p = nav.stack[nav.at];
  stepping = true;
  try {
    if (store.current !== p.host) select(p.host);
    setView(p.host, p.view);
  } finally {
    stepping = false;
  }
}

/** Open a tab: what is loaded and belongs there shows at once, then its own page loads. */
export function setView(host: string, view: View) {
  if (view === 'all') view = inboxView(host);
  if (viewOf(host) === view) return;
  if (host === store.current) track({ host, view });
  store.view[host] = view;
  ls.set(`view:${host}`, String(view));
  store.messages[host] = (store.messages[host] ?? []).filter((m) => inView(m, view));
  store.hasMore[host] = false;
  loadMessages(host).catch((e) => toast(String(e)));
}

function putThread(host: string, t: Thread) {
  store.threads[host] = sortThreads([...(store.threads[host] ?? []).filter((x) => x.id !== t.id), t]);
}

/** A new thread (or the existing one with that title), opened. */
export async function newThread(title: string, open = true): Promise<Thread | null> {
  const host = store.current;
  const clean = cleanTitle(title);
  if (!host || !clean) return null;
  try {
    const t = await api.createThread(host, clean);
    putThread(host, t);
    if (open) setView(host, t.id);
    return t;
  } catch (e) {
    toast(String(e));
    return null;
  }
}

export async function renameThread(host: string, t: Thread, title: string) {
  const clean = cleanTitle(title);
  if (!clean || clean === t.title) return;
  try {
    putThread(host, await api.renameThread(t.id, clean));
  } catch (e) {
    const taken = String(e).startsWith('409');
    toast(taken && t.inbox ? 'The Inbox keeps its title' : taken ? `A thread named ${clean} already exists` : String(e));
  }
}

/** Delete a thread (confirmed in the delete dialog): its messages go with it (`messages`), else
 * to the Inbox. */
export async function deleteThread(host: string, t: Thread, messages = false) {
  movingHere = true;
  try {
    const r = await api.deleteThread(t.id, messages);
    setThreads(host, (store.threads[host] ?? []).filter((x) => x.id !== t.id));
    if (messages) toast(`Deleted "${t.title}" and ${r.deleted === 1 ? '1 message' : `${r.deleted ?? 0} messages`}`);
  } catch (e) {
    toast(String(e));
  } finally {
    movedHere();
  }
}

/** Merge a thread into another (confirmed in the merge dialog): its messages move there and it is
 * deleted; its open tab follows. */
export async function mergeThread(host: string, from: Thread, into: Thread) {
  movingHere = true;
  try {
    const t = await api.mergeThread(from.id, into.id);
    if (viewOf(host) === from.id) setView(host, t.id);
    putThread(host, t);
    setThreads(host, (store.threads[host] ?? []).filter((x) => x.id !== from.id));
    toast(`Merged into ${t.title}`);
  } catch (e) {
    toast(String(e));
  } finally {
    movedHere();
  }
}

/** Merge the picked threads into the one named `title` (found or new); a tab open on one of them
 * follows. True when it went through. */
export async function mergeGroup(host: string, title: string, from: Thread[]): Promise<boolean> {
  const clean = cleanTitle(title);
  if (!clean || !from.length) return false;
  movingHere = true;
  try {
    const t = await api.mergeGroup(host, clean, from.map((x) => x.id));
    const gone = new Set(t.merged);
    const v = viewOf(host);
    if (typeof v === 'number' && gone.has(v)) setView(host, t.id);
    putThread(host, t);
    setThreads(host, (store.threads[host] ?? []).filter((x) => !gone.has(x.id)));
    toast(`Merged ${gone.size === 1 ? '1 thread' : `${gone.size} threads`} into ${t.title}`);
    return true;
  } catch (e) {
    toast(String(e));
    return false;
  } finally {
    movedHere();
  }
}

/** A change to a thread's pins; the thread comes back with them (every device gets it over SSE).
 * null (and a toast) when it failed. */
async function pinChange(host: string, call: () => Promise<Thread>): Promise<Thread | null> {
  try {
    const t = await call();
    putThread(host, t);
    return t;
  } catch (e) {
    toast(String(e));
    return null;
  }
}

/** A new last pin: a message of the thread, or a text with an optional title. */
export const addPin = (host: string, id: number, body: { text?: string; title?: string; message_id?: number }) =>
  pinChange(host, () => api.addPin(id, body));
export const editPin = (host: string, id: number, pin: number, body: { text?: string; title?: string }) =>
  pinChange(host, () => api.editPin(id, pin, body));
export const deletePin = (host: string, id: number, pin: number) => pinChange(host, () => api.deletePin(id, pin));
export const orderPins = (host: string, id: number, ids: number[]) => pinChange(host, () => api.orderPins(id, ids));

/** A thread's checklist changes the same way: the thread comes back with it. */
export const addChecks = (host: string, id: number, texts: string[]) => pinChange(host, () => api.addChecks(id, texts));
export const editCheck = (host: string, id: number, item: number, body: { text?: string; status?: ChecklistStatus }) =>
  pinChange(host, () => api.editCheck(id, item, body));
export const deleteCheck = (host: string, id: number, item: number) => pinChange(host, () => api.deleteCheck(id, item));
export const workOnCheck = (host: string, id: number, item: number, comment = '') => pinChange(host, () => api.workOnCheck(id, item, comment));
export const clearSummarize = (host: string, id: number) => pinChange(host, () => api.clearSummarize(id));
export const clearDismissed = (host: string, id: number) => pinChange(host, () => api.clearDismissed(id));

/** The checklist panel's refresh button: the host's threads (with their checklists) and its
 * status fetched again now, replacing what the panel shows. */
export async function refreshChecklist(host: string) {
  try {
    const [threads, hosts] = await Promise.all([api.threads(host), api.hosts()]);
    setThreads(host, threads);
    const h = hosts.find((x) => x.name === host);
    if (h) upsertHost(h);
  } catch (e) {
    toast(String(e));
  }
}

/** Move a message (with its replies in the same thread) to a thread (null: the Inbox). */
export async function moveMessage(m: Msg, thread: number | null) {
  movingHere = true;
  try {
    const { moved } = await api.moveMessage(m.id, thread);
    const n = moved.length;
    if (n) toast(`Moved ${n > 1 ? `${n} messages ` : ''}to ${threadTitle(m.host, thread) ?? 'thread'}`);
  } catch (e) {
    toast(String(e));
  } finally {
    movedHere();
  }
}

export function select(name: string) {
  if (name !== store.current) track({ host: name, view: viewOf(name) });
  store.current = name;
  store.replyTo = null;
  store.agent = null;
  store.sidebar = false;
  ls.set('host', name);
  if (!store.messages[name]) loadMessages(name).catch((e) => toast(String(e)));
  else markReadSoon();
  if (!store.threads[name]) loadThreads(name).catch(() => {});
  reportPresence();
}

/** Silence a thread on every device (push, toast and sound); messages and unread still show. */
export async function toggleThreadMute(host: string, t: Thread) {
  try {
    putThread(host, await api.muteThread(t.id, !t.muted));
    toast(t.muted ? `${t.title} unmuted` : `${t.title} muted on all devices`);
  } catch (e) {
    toast(String(e));
  }
}

/** Silence a host on every device (push, toast and sound); the unread count still updates. */
export async function toggleMute(host: string) {
  const muted = !store.muted.includes(host);
  store.muted = withMute(store.muted, host, muted);
  try {
    store.muted = await api.putMute(host, muted);
    toast(muted ? `${host} muted on all devices` : `${host} unmuted`);
  } catch (e) {
    store.muted = withMute(store.muted, host, !muted);
    toast(String(e));
  }
}

/** Leave a host out of the sidebar on every device; it still gets messages, pushes and unread counts. */
export async function toggleHidden(host: string) {
  const hidden = !store.hidden.includes(host);
  store.hidden = withMute(store.hidden, host, hidden);
  if (hidden) store.showHidden = false; // collapse, so the row visibly goes
  try {
    store.hidden = await api.putHidden(host, hidden);
  } catch (e) {
    store.hidden = withMute(store.hidden, host, !hidden);
    toast(String(e));
  }
}

/** Rename an assistant in the app (all devices); empty resets to its name. Routing keeps the name. */
export async function renameHost(host: string) {
  const h = store.hosts.find((x) => x.name === host);
  if (!h) return;
  const next = prompt(`Rename ${host} (empty resets to "${host}")`, h.display_name ?? '');
  if (next === null) return;
  try {
    h.display_name = (await api.putDisplayName(host, next)).display_name;
  } catch (e) {
    toast(String(e));
  }
}

/** Tell the hub which host this device is looking at, so it skips pushes for it. */
/** Tell the hub whether this device has the app visible (and which host is open),
 * so it skips OS pushes for messages that show in-app. */
export function reportPresence() {
  if (auth.state !== 'open') return;
  // a desktop window behind others is still "visible": count it only while focused
  const visible = document.visibilityState === 'visible' && document.hasFocus();
  api.presence(deviceId, visible ? store.current : null, visible).catch(() => {});
}

/** Open a deep link like `/?host=x#m12` (from a notification click); after unlock if locked. */
let deepLink: string | null = null;
export function openLink(url: string) {
  if (auth.state !== 'open') {
    deepLink = url;
    return;
  }
  const u = new URL(url, location.origin);
  const host = u.searchParams.get('host');
  if (host) select(host);
  const target = u.hash.slice(1);
  // a message outside the open tab: open its thread first
  const name = host ?? store.current;
  const id = Number(/^m(\d+)$/.exec(target)?.[1]);
  if (name && id && !store.messages[name]?.some((m) => m.id === id)) {
    api
      .messageThread(id)
      .then(({ thread_id }) => thread_id && setView(name, thread_id))
      .catch(() => {})
      .finally(() => flash(target));
  } else if (target) flash(target);
  if (location.search || location.hash) history.replaceState(null, '', '/');
}

/** Scroll element `target` (a message: `m12`) into view once it renders, with a brief highlight. */
function flash(target: string) {
  let tries = 0;
  const find = () => {
    const el = document.getElementById(target);
    if (el) {
      el.scrollIntoView({ block: 'center' });
      // brief highlight; remove first so a second jump to the same message plays it again
      el.classList.remove('jump-flash');
      void el.offsetWidth;
      el.classList.add('jump-flash');
    } else if (tries++ < 20) setTimeout(find, 150);
  };
  setTimeout(find, 100);
}

/** Jump to `host`'s message `id`, highlighted; when the open tab lacks it, first open its thread
 * (`thread`, null: the Inbox). */
export function goToMessage(host: string, id: number, thread: number | null) {
  if (!store.messages[host]?.some((m) => m.id === id)) setView(host, thread ?? inboxView(host));
  flash(`m${id}`);
}

/** A worker chip: jump to `host`'s message `id` (the request), loading its thread and older
 * pages when it is not rendered; an archived message only says so. */
export async function jumpToMessage(host: string, id: number) {
  if (store.current === host && store.messages[host]?.some((m) => m.id === id)) return flash(`m${id}`);
  let t: { thread_id: number | null; archived?: boolean };
  try {
    t = await api.messageThread(id);
  } catch {
    return toast(`#w${id} not found`);
  }
  if (t.archived) return toast(`#w${id} is archived (Clear + summarize)`);
  await openHit(host, { id, thread_id: t.thread_id });
}

/** Open a message found by search: its assistant, its thread (or the Inbox), then the message. Older
 * pages load until it is in the list. */
export async function openHit(host: string, hit: { id: number; thread_id: number | null }) {
  if (store.current !== host) select(host);
  setView(host, hitView(hit));
  for (let tries = 0; tries < 50 && !store.messages[host]?.some((m) => m.id === hit.id); tries++) {
    if (store.loading[host]) await new Promise((r) => setTimeout(r, 100));
    else if (store.hasMore[host]) await loadMessages(host, true);
    else break;
  }
  flash(`m${hit.id}`);
}

/** Open a ref written in one of `host`'s messages: #w12 and #p12 jump to that message, t5 opens the
 * thread (already open: scrolls to its latest message). */
export function openRef(host: string, ref: Ref) {
  if (ref.kind === 'thread') {
    if (store.current !== host) select(host);
    const to = threadRefTarget(viewOf(host), ref.id, store.messages[host] ?? []);
    if (to && 'view' in to) setView(host, to.view);
    else if (to) flash(`m${to.msg}`);
    return;
  }
  // #p is the shared peer id; this chat's copy of that message may have its own id
  const id = ref.kind === 'peer' ? (store.messages[host]?.find((m) => m.peer_ref === ref.id)?.id ?? ref.id) : ref.id;
  openLink(`/?host=${encodeURIComponent(host)}#m${id}`);
}

/** enhance options for `host`'s messages: its threads, so t<id> refs link, and how to open a ref. */
export const refOpts = (host: string): RefOpts => ({
  threads: (store.threads[host] ?? []).map((t) => t.id),
  open: (ref) => openRef(host, ref),
});

let es: EventSource | null = null;
function connect() {
  if (es) return;
  const src = (es = new EventSource('/api/events'));
  src.onopen = async () => {
    store.connected = true;
    api.links().then((l) => (store.links = l)).catch(() => {});
    api.mutes().then((m) => (store.muted = m)).catch(() => {});
    api.hidden().then((h) => (store.hidden = h)).catch(() => {});
    api.requests().then((r) => (store.requests = r)).catch(() => {});
    api.rootRequests().then((r) => (store.rootRequests = r)).catch(() => {});
    loadMenuPrefs();
    try {
      const hosts = await api.hosts();
      store.hosts = hosts;
      store.messages = {};
      store.threads = {};
      if (!store.current || !hosts.some((h) => h.name === store.current)) {
        store.current = hosts[0]?.name ?? null;
      }
      if (store.current) loadThreads(store.current).catch(() => {});
      if (store.current) await loadMessages(store.current);
    } finally {
      store.ready = true;
    }
    reportPresence();
    resyncPush().catch(() => {});
    checkBuild();
  };
  src.onerror = () => {
    store.connected = false;
    // closed for good (401 when locked, or an error page): ask the hub before trying again
    if (src.readyState !== EventSource.CLOSED || es !== src) return;
    es = null;
    checkAuth().then(() => auth.state === 'open' && setTimeout(() => auth.state === 'open' && connect(), 3000));
  };
  src.addEventListener('mutes', (e) => (store.muted = JSON.parse((e as MessageEvent).data).hosts));
  src.addEventListener('hidden', (e) => (store.hidden = JSON.parse((e as MessageEvent).data).hosts));
  src.addEventListener('root_requests', (e) => (store.rootRequests = JSON.parse((e as MessageEvent).data).requests));
  src.addEventListener('device_requests', (e) => (store.requests = JSON.parse((e as MessageEvent).data).requests));
  src.addEventListener('links', (e) => (store.links = JSON.parse((e as MessageEvent).data).links));
  src.addEventListener('msgmenu', (e) => setMenuPrefs(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('host_info', (e) => onHostInfo(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('peers', (e) => onPeers(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('host', (e) => upsertHost(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('host_removed', (e) => onHostRemoved(JSON.parse((e as MessageEvent).data).host));
  src.addEventListener('threads', (e) => {
    const d = JSON.parse((e as MessageEvent).data);
    setThreads(d.host, d.threads);
  });
  src.addEventListener('message', (e) => {
    const m = JSON.parse((e as MessageEvent).data);
    announce(m);
    upsertMsg(m);
  });
  // Clear + summarize archived (or restored) a thread's messages: the open thread reloads
  src.addEventListener('archived', (e) => {
    const d = JSON.parse((e as MessageEvent).data);
    if (viewOf(d.host) === d.thread) loadMessages(d.host).catch(() => {});
  });
  src.addEventListener('messages_deleted', (e) => onDeleted(JSON.parse((e as MessageEvent).data)));
}

/** A thread was deleted with its messages (on any device): they leave the chat and the reply box. */
function onDeleted(d: { host: string; ids: number[] }) {
  const list = store.messages[d.host];
  if (list) store.messages[d.host] = dropMessages(list, d.ids);
  if (store.replyTo?.host === d.host && d.ids.includes(store.replyTo.id)) store.replyTo = null;
}

// an open tab or installed app keeps the build it loaded, so after a hub update it reloads into
// the new one: at once when it is opened again or nobody is looking, else the next time it is left
let newBuild = false;
async function checkBuild(now = false) {
  if (newBuild) return;
  const running = bundleOf(document.querySelector<HTMLScriptElement>('script[type="module"][src]')?.src);
  try {
    const r = await fetch('/', { cache: 'no-store' });
    if (r.ok && isNewBuild(running, await r.text())) newBuild = true;
  } catch {
    return;
  }
  if (newBuild && (now || document.visibilityState === 'hidden')) location.reload();
}

/** Once at startup; the data comes with start() after the PIN lock says this device is open. */
export function init() {
  unlockAudio();
  const link = new URLSearchParams(location.search).get('host');
  if (link) {
    store.current = link;
    deepLink = location.href;
  }
  document.addEventListener('visibilitychange', () => {
    if (newBuild) return location.reload();
    markReadSoon();
    reportPresence();
    if (document.visibilityState === 'visible') checkBuild(true);
  });
  window.addEventListener('blur', () => newBuild && location.reload());
  window.addEventListener('focus', reportPresence);
  window.addEventListener('blur', reportPresence);
  window.addEventListener('pagehide', reportPresence);
  setInterval(reportPresence, 30_000);
  reportPresence();
  navigator.serviceWorker?.addEventListener('message', (e) => e.data?.open && openLink(e.data.open));
}

/** Unlocked: load everything and listen for live events. */
export function start() {
  api.me().then((me) => (store.me = me)).catch(() => {});
  connect();
  const link = deepLink;
  deepLink = null;
  if (link) openLink(link);
}

/** Locked: close the event stream and drop everything loaded, so no data stays in the app. */
export function stop() {
  es?.close();
  es = null;
  Object.assign(store, {
    hosts: [],
    links: [],
    messages: {},
    hasMore: {},
    loading: {},
    older: {},
    threads: {},
    replyTo: null,
    connected: false,
    me: null,
    sidebar: false,
    palette: null,
    search: false,
    help: false,
    settings: false,
    agent: null,
    needs: null,
    toast: '',
    muted: [],
    hidden: [],
    showHidden: false,
  });
  Object.assign(panel, { hosts: {}, refreshing: {}, peers: null });
}

let tempId = 0;
function optimistic(host: string, fields: Partial<Msg>): Msg {
  const m: Msg = {
    id: --tempId,
    host,
    direction: 'in',
    kind: 'text',
    text: '',
    html: '',
    reply_to: null,
    buttons: null,
    form: null,
    select: null,
    answer: null,
    reactions: [],
    audio_url: null,
    user: null,
    created_at: new Date().toISOString(),
    pending: true,
    // sent from a thread tab: shows there right away
    thread_id: threadOf(host),
    ...fields,
  };
  store.messages[host]?.push(m);
  return m;
}

/** Resolves to the sent message's id, or null when sending failed. */
async function settle(host: string, id: number, p: Promise<Msg>): Promise<number | null> {
  const list = () => store.messages[host] ?? [];
  try {
    const real = await p;
    store.messages[host] = list().filter((m) => m.id !== id);
    upsertMsg(real);
    return real.id;
  } catch (e) {
    const m = list().find((x) => x.id === id);
    if (m) m.failed = true;
    toast(`Send failed: ${e}`);
    return null;
  }
}

const escape = (s: string) =>
  s.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]!);

/** The in-thread filter of a host's tab (all, messages, subagent work, one agent). */
export const filterOf = (host: string, view: View): RowFilter => store.rowFilter[`${host}|${view}`] ?? loadFilter(host, view);

/** Opening a work view brings each agent's request and replies along; the toggle hides them. */
export function setFilter(host: string, view: View, f: RowFilter) {
  if (onWork(f) && !onWork(filterOf(host, view))) f = { ...f, mine: true };
  store.rowFilter[`${host}|${view}`] = f;
  saveFilter(host, view, f);
}

export const clearFilter = (host: string, view: View) => setFilter(host, view, { ...filterOf(host, view), show: 'all' });

/** Delete subagent rows (confirmed in the dialog): they leave this list at once and every other
 * device drops them on the hub's messages_deleted event. All rows of the picked agent: back to All. */
export async function deleteRows(d: RowDelete) {
  try {
    const r = d.id ? await api.deleteRow(d.id) : await api.deleteWorkerRows(d.thread, d.name);
    const list = store.messages[d.host];
    if (list) store.messages[d.host] = dropMessages(list, r.deleted);
    const view = viewOf(d.host);
    if (!d.id && selectedAgent(filterOf(d.host, view)) === d.name) clearFilter(d.host, view);
    const n = r.deleted.length;
    toast(`Deleted ${n} ${n === 1 ? 'row' : 'rows'} from ${d.name}`);
  } catch (e) {
    toast(String(e));
  }
}

/** `to`: the selected agent; the message shows under it and goes to it while it runs. */
export function send(text: string, run?: Run, to?: { worker: string; agent_id: string | null }) {
  const host = store.current;
  if (!host || !text.trim()) return;
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const t = optimistic(host, { text, html: escape(text), reply_to: reply, worker: to?.worker ?? null });
  settle(host, t.id, api.send(host, text, reply, threadOf(host), run, to));
}

/** `after`: the attachments sent with this voice note; it goes once they are in, as a reply to
 * them, so the assistant gets the files first and the spoken request right after. */
export function sendVoice(blob: Blob, after?: Promise<number | null>, run?: Run) {
  const host = store.current;
  if (!host) return;
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const thread = threadOf(host);
  const t = optimistic(host, { kind: 'voice', audio_url: URL.createObjectURL(blob), reply_to: reply });
  const go = async () => api.voice(host, blob, after ? ((await after) ?? reply) : reply, thread, run);
  settle(host, t.id, go());
}

export function sendPhotos(files: File[], text: string, run?: Run): Promise<number | null> {
  const host = store.current;
  if (!host || !files.length) return Promise.resolve(null);
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const t = optimistic(host, {
    kind: 'photo',
    text,
    html: escape(text),
    images: files.map((f) => URL.createObjectURL(f)),
    reply_to: reply,
  });
  return settle(host, t.id, api.photos(host, files, text, reply, threadOf(host), run));
}

export function sendFiles(files: File[], text: string, run?: Run): Promise<number | null> {
  const host = store.current;
  if (!host || !files.length) return Promise.resolve(null);
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const t = optimistic(host, {
    kind: 'file',
    text,
    html: escape(text),
    files: files.map((f) => ({ url: URL.createObjectURL(f), name: f.name, size: f.size, type: f.type })),
    reply_to: reply,
  });
  return settle(host, t.id, api.files(host, files, text, reply, threadOf(host), run));
}

export async function runCommand(cmd: Command, args?: string) {
  const host = store.current;
  if (!host) return;
  if (cmd.confirm && !confirm(`Run /${cmd.name} on ${host}?`)) return;
  try {
    await api.run(host, cmd.name, args);
    if (cmd.action) toast(`/${cmd.name} sent`);
  } catch (e) {
    toast(String(e));
  }
}

export async function control(
  action: string,
  extra: { agent_id?: string; process_id?: string; text?: string; provider?: string } = {},
  host = store.current,
) {
  if (!host) return;
  try {
    await api.control(host, action, extra);
    toast(action === 'interrupt' ? 'Interrupt sent' : action === 'restart' ? 'Restart sent' : 'Sent');
  } catch (e) {
    toast(String(e));
  }
}

export function interrupt(host = store.current) {
  if (host && confirm(`Interrupt the master on ${host}?`)) control('interrupt', {}, host);
}

/** Kill and relaunch the agent CLI in its tmux pane, resuming the same chat. */
export function restartSession(host: string) {
  if (confirm(`Restart the session on ${host}? It stops what it is doing and resumes the same chat.`))
    control('restart', {}, host);
}

export async function answer(m: Msg, type: string, value: unknown): Promise<boolean> {
  try {
    await api.answer(m.id, type, value);
    return true;
  } catch (e) {
    toast(String(e));
    return false;
  }
}

export async function setEffort(host: string, levels: Partial<Omit<Effort, 'saved'>>) {
  try {
    const r = await api.putEffort(host, levels);
    const h = store.hosts.find((x) => x.name === host);
    if (h) h.effort = { main: r.main, agents: r.agents, saved: r.saved, codex: r.codex, claude: r.claude, copilot: r.copilot };
    toast(r.queued ? `Effort sent to ${host}` : 'Effort saved');
  } catch (e) {
    toast(String(e));
  }
}
