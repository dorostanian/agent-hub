import type { AccessRequest } from './auth.svelte';
import type { Effort } from './effort';
import type { FactChange, HostSettings, InfoPart, JobPatch, JobSetting, PeerPatch, PeerPolicy } from './hostinfo';
import type { Answer } from './msgmenu';
import type { TtsSettings } from './readaloud';
import type { SecretItem } from './secrets';
import { viewQuery } from './threads';
import type { AppLink, ChecklistStatus, Command, Host, Msg, PushSettings, Thread, ThreadGroup, View } from './types';

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  const r = await fetch(path, {
    method,
    headers: form || body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: form ? body : body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
  return r.json();
}

const h = (name: string) => `/api/hosts/${encodeURIComponent(name)}`;

// root helper: an allowlisted command the assistant asked to run as root (approve needs the PIN)
export type RootRequest = { id: number; host: string; action: string; label: string; argv: string[]; reason: string; status: string; created_at: string; expires_at: string };
export type TrustedDevice = { id: number; name: string; created_at: string; last_seen: string; current: boolean };
export type NodeAccess = { name: string; id: number | null; enrolled_at: string | null; last_seen: string | null };
// a message found by search: its assistant, its thread (null: none) and the text around the match
export type SearchHit = { id: number; host: string; thread_id: number | null; thread: string | null; direction: 'in' | 'out'; created_at: string; snippet: string };

export type Run = { model: string; effort: string };

export const api = {
  // device approval (PIN lock); revoking a device ends its sessions
  requests: () => req<AccessRequest[]>('GET', '/api/auth/requests'),
  answerRequest: (id: number, verdict: 'approve' | 'deny') => req<AccessRequest>('POST', `/api/auth/requests/${id}/${verdict}`),
  rootRequests: () => req<RootRequest[]>('GET', '/api/root/requests'),
  approveRoot: (id: number, pin: string) => req<RootRequest>('POST', `/api/root/requests/${id}/approve`, { pin }),
  denyRoot: (id: number) => req<RootRequest>('POST', `/api/root/requests/${id}/deny`),
  rootKey: () => req<{ key: string }>('GET', '/api/root/key'),
  devices: () => req<TrustedDevice[]>('GET', '/api/auth/devices'),
  revokeDevice: (id: number) => req<{ signed_out: number }>('DELETE', `/api/auth/devices/${id}`),
  nodes: () => req<{ required: boolean; nodes: NodeAccess[] }>('GET', '/api/auth/nodes'),
  revokeNode: (id: number) => req('DELETE', `/api/auth/nodes/${id}`),
  me: () => req<{ login: string | null; name: string | null }>('GET', '/api/me'),
  hosts: () => req<Host[]>('GET', '/api/hosts'),
  messages: (host: string, before?: number, view: View = 'all') =>
    req<Msg[]>('GET', `${h(host)}/messages?limit=150${before ? `&before=${before}` : ''}${viewQuery(view)}`),
  // thread_id: sent from a thread tab, the message lands in that thread
  // model / effort: the composer's picks for this request's subagents, null = the Subagents setting
  send: (host: string, text: string, reply_to?: number | null, thread_id?: number | null, run?: Run, to?: { worker: string; agent_id: string | null }) =>
    req<Msg>('POST', `${h(host)}/messages`, { text, reply_to, thread_id, model: run?.model || null, effort: run?.effort || null, ...to }),
  voice: (host: string, blob: Blob, reply_to?: number | null, thread_id?: number | null, run?: Run) => {
    const fd = new FormData();
    const ext = blob.type.includes('mp4') ? 'm4a' : blob.type.includes('ogg') ? 'ogg' : 'webm';
    fd.append('file', blob, `voice.${ext}`);
    if (reply_to) fd.append('reply_to', String(reply_to));
    if (thread_id) fd.append('thread_id', String(thread_id));
    if (run?.model) fd.append('model', run.model);
    if (run?.effort) fd.append('effort', run.effort);
    return req<Msg>('POST', `${h(host)}/voice`, fd);
  },
  photos: (host: string, files: File[], text: string, reply_to?: number | null, thread_id?: number | null, run?: Run) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f, f.name || 'photo'));
    fd.append('text', text);
    if (reply_to) fd.append('reply_to', String(reply_to));
    if (thread_id) fd.append('thread_id', String(thread_id));
    if (run?.model) fd.append('model', run.model);
    if (run?.effort) fd.append('effort', run.effort);
    return req<Msg>('POST', `${h(host)}/photos`, fd);
  },
  files: (host: string, files: File[], text: string, reply_to?: number | null, thread_id?: number | null, run?: Run) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f, f.name || 'file'));
    fd.append('text', text);
    if (reply_to) fd.append('reply_to', String(reply_to));
    if (thread_id) fd.append('thread_id', String(thread_id));
    if (run?.model) fd.append('model', run.model);
    if (run?.effort) fd.append('effort', run.effort);
    return req<Msg>('POST', `${h(host)}/files`, fd);
  },
  // messages of one assistant's chat that contain q, newest first, in every thread
  search: (host: string, q: string) => req<SearchHit[]>('GET', `${h(host)}/search?q=${encodeURIComponent(q)}&limit=50`),
  // the same over every assistant's messages (newest first, hidden ones too)
  searchAll: (q: string) => req<SearchHit[]>('GET', `/api/search?q=${encodeURIComponent(q)}&limit=50`),
  threads: (host: string) => req<Thread[]>('GET', `${h(host)}/threads`),
  createThread: (host: string, title: string) => req<Thread>('POST', `${h(host)}/threads`, { title }),
  renameThread: (id: number, title: string) => req<Thread>('PUT', `/api/threads/${id}`, { title }),
  muteThread: (id: number, muted: boolean) => req<Thread>('PUT', `/api/threads/${id}/mute`, { muted }),
  // messages: delete them too, else they move to the Inbox
  deleteThread: (id: number, messages = false) =>
    req<{ ok: boolean; moved?: number; deleted?: number }>('DELETE', `/api/threads/${id}${messages ? '?messages=true' : ''}`),
  // subagent progress rows: one row, or every row of one agent in a thread (ids deleted)
  deleteRow: (id: number) => req<{ ok: boolean; deleted: number[] }>('DELETE', `/api/messages/${id}`),
  deleteWorkerRows: (thread: number, name: string) =>
    req<{ ok: boolean; deleted: number[] }>('DELETE', `/api/threads/${thread}/workers?name=${encodeURIComponent(name)}`),
  // every message of thread `id` moves to `into`, then `id` is deleted; returns the target
  mergeThread: (id: number, into: number) =>
    req<Thread & { moved: number }>('POST', `/api/threads/${id}/merge`, { into }),
  // groups of threads on one topic with a suggested name, and merging picked ones into a named thread
  similarThreads: (host: string) => req<ThreadGroup[]>('GET', `${h(host)}/threads/similar`),
  mergeGroup: (host: string, title: string, ids: number[]) =>
    req<Thread & { moved: number; merged: number[]; created: boolean }>('POST', `${h(host)}/threads/merge`, { title, ids }),
  // a thread's pins: each call returns the thread with its pins; a new one (the text of
  // message_id, one of the thread's, else text) goes last
  addPin: (id: number, body: { text?: string; title?: string; message_id?: number }) =>
    req<Thread>('POST', `/api/threads/${id}/pins`, body),
  editPin: (id: number, pin: number, body: { text?: string; title?: string }) =>
    req<Thread>('PUT', `/api/threads/${id}/pins/${pin}`, body),
  deletePin: (id: number, pin: number) => req<Thread>('DELETE', `/api/threads/${id}/pins/${pin}`),
  orderPins: (id: number, ids: number[]) => req<Thread>('PUT', `/api/threads/${id}/pins`, { ids }),
  // a thread's checklist: each call returns the thread with it
  addChecks: (id: number, texts: string[]) => req<Thread>('POST', `/api/threads/${id}/checklist`, { texts }),
  editCheck: (id: number, item: number, body: { text?: string; status?: ChecklistStatus }) =>
    req<Thread>('PUT', `/api/threads/${id}/checklist/${item}`, body),
  deleteCheck: (id: number, item: number) => req<Thread>('DELETE', `/api/threads/${id}/checklist/${item}`),
  // Work on this: the item goes in progress and the assistant gets a message in the thread
  workOnCheck: (id: number, item: number, comment = '') => req<Thread>('POST', `/api/threads/${id}/checklist/${item}/work`, { comment }),
  // Clear + summarize: the assistant pins a summary, then archives the older messages
  clearSummarize: (id: number) => req<Thread>('POST', `/api/threads/${id}/clear-summarize`),
  clearDismissed: (id: number) => req<Thread>('DELETE', `/api/threads/${id}/checklist?status=dismissed`),
  // null = to the Inbox; its replies in the same thread move along
  moveMessage: (id: number, thread_id: number | null) =>
    req<{ moved: number[] }>('PUT', `/api/messages/${id}/thread`, { thread_id }),
  // the thread a message is in, so a link to it opens that tab
  messageThread: (id: number) => req<{ thread_id: number | null; archived?: boolean }>('GET', `/api/messages/${id}/thread`),
  // the assistant's replies to a message, with the thread each sits in ("Go to answer")
  replies: (id: number) => req<Answer[]>('GET', `/api/messages/${id}/replies`),
  putEffort: (host: string, levels: Partial<Omit<Effort, 'saved'>>) =>
    req<Effort & { queued: boolean }>('PUT', `${h(host)}/settings/effort`, levels),
  // settings: hub-wide under /api/settings, per assistant under /api/hosts/{name}/settings
  tts: () => req<TtsSettings>('GET', '/api/settings/tts'),
  putTts: (voice: string) => req<TtsSettings>('PUT', '/api/settings/tts', { voice }),
  peers: () => req<PeerPolicy>('GET', '/api/settings/peers'),
  putPeers: (patch: PeerPatch) => req<PeerPolicy & { dropped: number }>('PUT', '/api/settings/peers', patch),
  hostSettings: (host: string) => req<HostSettings>('GET', `${h(host)}/settings`),
  refreshHost: (host: string, parts: InfoPart[]) => req<{ req: string }>('POST', `${h(host)}/settings/refresh`, { parts }),
  // model, effort and schedule of one scheduled job; a missing field stays as it is
  putJob: (host: string, job: string, patch: JobPatch) =>
    req<{ jobs: Record<string, JobSetting>; queued: boolean }>('PUT', `${h(host)}/settings/jobs/${encodeURIComponent(job)}`, patch),
  runJob: (host: string, job: string) => req<{ req: string }>('POST', `${h(host)}/settings/schedules/${encodeURIComponent(job)}/run`),
  editLater: (host: string, id: string, patch: { when?: string; prompt?: string }) =>
    req<{ req: string }>('PUT', `${h(host)}/settings/later/${encodeURIComponent(id)}`, patch),
  runLater: (host: string, id: string) => req<{ req: string }>('POST', `${h(host)}/settings/later/${encodeURIComponent(id)}/run`),
  deleteLater: (host: string, id: string) => req<{ req: string }>('DELETE', `${h(host)}/settings/later/${encodeURIComponent(id)}`),
  reloadRules: (host: string) => req<{ req: string }>('POST', `${h(host)}/settings/rules/reload`),
  // secrets of one assistant: names and masked values only, the hub never returns a value
  hostSecrets: (host: string) => req<{ items: SecretItem[] }>('GET', `${h(host)}/settings/secrets`),
  putHostSecret: (host: string, name: string, value: string) =>
    req<SecretItem>('PUT', `${h(host)}/settings/secrets/${encodeURIComponent(name)}`, { value }),
  deleteHostSecret: (host: string, name: string) =>
    req<{ ok: boolean }>('DELETE', `${h(host)}/settings/secrets/${encodeURIComponent(name)}`),
  toggleConnector: (host: string, name: string, enabled: boolean) =>
    req<{ req: string }>('PUT', `${h(host)}/settings/connectors`, { name, enabled }),
  proposeFact: (host: string, change: FactChange) => req<{ req: string }>('POST', `${h(host)}/settings/knowledge`, change),
  links: () => req<AppLink[]>('GET', '/api/links'),
  putLinks: (links: AppLink[]) => req<AppLink[]>('PUT', '/api/links', { links }),
  read: (host: string, last_id: number) => req('POST', `${h(host)}/read`, { last_id }),
  control: (host: string, action: string, extra: { agent_id?: string; process_id?: string; text?: string } = {}) =>
    req('POST', `${h(host)}/control`, { action, ...extra }),
  run: (host: string, name: string, args?: string) =>
    req('POST', `${h(host)}/commands/${encodeURIComponent(name)}/run`, { args: args || null }),
  putCommands: (host: string, commands: Command[]) =>
    req('PUT', `${h(host)}/commands`, { commands }),
  putPrefs: (host: string, prefs: Record<string, unknown>) => req('PUT', `${h(host)}/prefs`, prefs),
  pushKey: () => req<{ public_key: string }>('GET', '/api/push/key'),
  pushSubscribe: (body: unknown) => req('POST', '/api/push/subscribe', body),
  pushUnsubscribe: (device_id: string) => req('POST', '/api/push/unsubscribe', { device_id }),
  pushSettings: (device_id: string, host: string) =>
    req<{ subscribed: boolean; settings: PushSettings }>(
      'GET',
      `/api/push/settings?device_id=${encodeURIComponent(device_id)}&host=${encodeURIComponent(host)}`,
    ),
  putPushSettings: (device_id: string, host: string, settings: PushSettings) =>
    req<PushSettings>('PUT', '/api/push/settings', { device_id, host, settings }),
  mutes: () => req<string[]>('GET', '/api/push/mutes'),
  putMute: (host: string, muted: boolean) => req<string[]>('PUT', '/api/push/mutes', { host, muted }),
  hidden: () => req<string[]>('GET', '/api/settings/hidden'),
  putHidden: (host: string, hidden: boolean) => req<string[]>('PUT', '/api/settings/hidden', { host, hidden }),
  putDisplayName: (host: string, display_name: string) =>
    req<{ display_name: string | null }>('PUT', `/api/hosts/${encodeURIComponent(host)}/display-name`, { display_name }),
  removeHost: (host: string, force: boolean) =>
    req<{ ok: boolean; messages: number; threads: number }>(
      'DELETE',
      `/api/hosts/${encodeURIComponent(host)}${force ? '?force=true' : ''}`,
    ),
  pushTest: (device_id: string) =>
    req<{ ok: boolean; status: number | null }>('POST', '/api/push/test', { device_id }),
  pushDevices: () =>
    req<{ device_id: string; label: string; service: string | null; created_at: string | null }[]>(
      'GET',
      '/api/push/devices',
    ),
  // keepalive so the "hidden" report still goes out while iOS backgrounds the app
  presence: (device_id: string, host: string | null, visible: boolean) =>
    fetch('/api/push/presence', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_id, host, visible }),
      keepalive: true,
    }),
  statusTap: (host: string, item: number, label: string, text: string) =>
    req('POST', `/api/hosts/${encodeURIComponent(host)}/status/tap`, { item, label, text }),
  statusReply: (host: string, item: number, text: string, reply: string) =>
    req('POST', `/api/hosts/${encodeURIComponent(host)}/status/reply`, { item, text, reply }),
  statusDismiss: (host: string, item: number, text: string) =>
    req('POST', `/api/hosts/${encodeURIComponent(host)}/status/dismiss`, { item, text }),
  itemTap: (id: number, item: number, label: string, text: string) =>
    req('POST', `/api/messages/${id}/items/tap`, { item, label, text }),
  itemReply: (id: number, item: number, text: string, reply: string) =>
    req('POST', `/api/messages/${id}/items/reply`, { item, text, reply }),
  answer: (id: number, type: string, value: unknown) =>
    req('POST', `/api/messages/${id}/answer`, { type, value }),
  actionDone: (id: number) => req<Msg>('POST', `/api/messages/${id}/done`),
};
