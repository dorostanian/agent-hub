import { api } from './api';
import { auth, checkAuth, type AccessRequest } from './auth.svelte';
import { DEFAULT_EFFORT, type Effort } from './effort';
import { loadMenuPrefs, setMenuPrefs } from './menu.svelte';
import { onHostInfo, onPeers, panel } from './settings.svelte';
import { deviceId } from './push';
import { shouldToast, withMute } from './notify';
import { playBlip, shouldPlay, soundOn, unlockAudio } from './sound';
import { plain } from './util';
import type { AppLink, Command, Host, Msg } from './types';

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
  effort: { ...DEFAULT_EFFORT } as Effort,
  current: ls.get('host') as string | null,
  messages: {} as Record<string, Msg[]>,
  hasMore: {} as Record<string, boolean>,
  replyTo: null as Msg | null,
  connected: false,
  me: null as { login: string | null; name: string | null } | null,
  sidebar: false,
  palette: null as null | 'all' | 'commands',
  help: false,
  settings: false,
  agent: null as string | null,
  // "Needs you" popup: open when set, placed under its top-bar button
  needs: null as null | { top: number; right: number },
  now: Date.now(),
  toast: '',
  muted: [] as string[], // hosts silenced on every device: no push, toast or sound
  requests: [] as AccessRequest[], // new devices and nodes waiting for approval
  dark: typeof document !== 'undefined' && document.documentElement.classList.contains('dark'),
});

setInterval(() => (store.now = Date.now()), 1000);

export const currentHost = () => store.hosts.find((h) => h.name === store.current) ?? null;
export const isTouch = () => matchMedia('(pointer: coarse)').matches;

export function toast(text: string) {
  store.toast = text;
  setTimeout(() => store.toast === text && (store.toast = ''), 3000);
}

export function toggleTheme() {
  store.dark = !store.dark;
  document.documentElement.classList.toggle('dark', store.dark);
  ls.set('theme', store.dark ? 'dark' : 'light');
}

const order = (m: Msg) => (m.id < 0 ? 1e12 - m.id : m.id);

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
  const visible = document.visibilityState === 'visible';
  const muted = store.muted.includes(m.host);
  if (shouldPlay({ direction: m.direction, kind: m.kind, live: true, fresh, visible, enabled: soundOn(m.host) && !muted })) playBlip();
  if (shouldToast({ direction: m.direction, kind: m.kind, host: m.host, current: store.current, fresh, visible, muted })) toast(`${m.host}: ${plain(m.html).slice(0, 90)}`);
}

function upsertMsg(m: Msg) {
  const list = store.messages[m.host];
  if (!list) return;
  const i = list.findIndex((x) => x.id === m.id);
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
    if (last > h.last_read_id) api.read(h.name, last).catch(() => {});
  }, 300);
}

export async function loadMessages(name: string, older = false) {
  const list = store.messages[name];
  const before = older && list?.length ? list.find((m) => m.id > 0)?.id : undefined;
  const rows = await api.messages(name, before);
  store.hasMore[name] = rows.length >= 150;
  store.messages[name] = older && list ? [...rows, ...list] : rows;
  maxSeen = Math.max(maxSeen, ...rows.map((m) => m.id));
  markReadSoon();
}

export function select(name: string) {
  store.current = name;
  store.replyTo = null;
  store.agent = null;
  store.sidebar = false;
  ls.set('host', name);
  if (!store.messages[name]) loadMessages(name).catch((e) => toast(String(e)));
  else markReadSoon();
  reportPresence();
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

/** Tell the hub which host this device is looking at, so it skips pushes for it. */
/** Tell the hub whether this device has the app visible (and which host is open),
 * so it skips OS pushes for messages that show in-app. */
export function reportPresence() {
  if (auth.state !== 'open') return;
  const visible = document.visibilityState === 'visible';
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
  if (target) {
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
  if (location.search || location.hash) history.replaceState(null, '', '/');
}

let es: EventSource | null = null;
function connect() {
  if (es) return;
  const src = (es = new EventSource('/api/events'));
  src.onopen = async () => {
    store.connected = true;
    api.links().then((l) => (store.links = l)).catch(() => {});
    api.effort().then((e) => (store.effort = e)).catch(() => {});
    api.mutes().then((m) => (store.muted = m)).catch(() => {});
    api.requests().then((r) => (store.requests = r)).catch(() => {});
    loadMenuPrefs();
    const hosts = await api.hosts();
    store.hosts = hosts;
    store.messages = {};
    if (!store.current || !hosts.some((h) => h.name === store.current)) {
      store.current = hosts[0]?.name ?? null;
    }
    if (store.current) await loadMessages(store.current);
    reportPresence();
  };
  src.onerror = () => {
    store.connected = false;
    // closed for good (401 when locked, or an error page): ask the hub before trying again
    if (src.readyState !== EventSource.CLOSED || es !== src) return;
    es = null;
    checkAuth().then(() => auth.state === 'open' && setTimeout(() => auth.state === 'open' && connect(), 3000));
  };
  src.addEventListener('effort', (e) => (store.effort = JSON.parse((e as MessageEvent).data)));
  src.addEventListener('mutes', (e) => (store.muted = JSON.parse((e as MessageEvent).data).hosts));
  src.addEventListener('device_requests', (e) => (store.requests = JSON.parse((e as MessageEvent).data).requests));
  src.addEventListener('links', (e) => (store.links = JSON.parse((e as MessageEvent).data).links));
  src.addEventListener('msgmenu', (e) => setMenuPrefs(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('host_info', (e) => onHostInfo(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('peers', (e) => onPeers(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('host', (e) => upsertHost(JSON.parse((e as MessageEvent).data)));
  src.addEventListener('message', (e) => {
    const m = JSON.parse((e as MessageEvent).data);
    announce(m);
    upsertMsg(m);
  });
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
    markReadSoon();
    reportPresence();
  });
  window.addEventListener('focus', reportPresence);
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
    replyTo: null,
    connected: false,
    me: null,
    sidebar: false,
    palette: null,
    help: false,
    settings: false,
    agent: null,
    needs: null,
    toast: '',
    muted: [],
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
    ...fields,
  };
  store.messages[host]?.push(m);
  return m;
}

async function settle(host: string, id: number, p: Promise<Msg>) {
  const list = () => store.messages[host] ?? [];
  try {
    const real = await p;
    store.messages[host] = list().filter((m) => m.id !== id);
    upsertMsg(real);
  } catch (e) {
    const m = list().find((x) => x.id === id);
    if (m) m.failed = true;
    toast(`Send failed: ${e}`);
  }
}

const escape = (s: string) =>
  s.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]!);

export function send(text: string) {
  const host = store.current;
  if (!host || !text.trim()) return;
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const t = optimistic(host, { text, html: escape(text), reply_to: reply });
  settle(host, t.id, api.send(host, text, reply));
}

export function sendVoice(blob: Blob) {
  const host = store.current;
  if (!host) return;
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const t = optimistic(host, { kind: 'voice', audio_url: URL.createObjectURL(blob), reply_to: reply });
  settle(host, t.id, api.voice(host, blob, reply));
}

export function sendPhotos(files: File[], text: string) {
  const host = store.current;
  if (!host || !files.length) return;
  const reply = store.replyTo?.id ?? null;
  store.replyTo = null;
  const t = optimistic(host, {
    kind: 'photo',
    text,
    html: escape(text),
    images: files.map((f) => URL.createObjectURL(f)),
    reply_to: reply,
  });
  settle(host, t.id, api.photos(host, files, text, reply));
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
  extra: { agent_id?: string; process_id?: string; text?: string } = {},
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

export async function answer(m: Msg, type: string, value: unknown) {
  try {
    await api.answer(m.id, type, value);
  } catch (e) {
    toast(String(e));
  }
}

export async function setEffort(levels: Partial<Pick<Effort, 'main' | 'agents'>>) {
  try {
    const r = await api.putEffort(levels);
    store.effort = { main: r.main, agents: r.agents, saved: r.saved };
    const n = r.queued.length;
    toast(n ? `Effort sent to ${n} assistant${n > 1 ? 's' : ''}` : 'Effort saved');
  } catch (e) {
    toast(String(e));
  }
}
