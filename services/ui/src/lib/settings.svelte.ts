// Settings panel state, kept apart from the main store: which scope and tab is open, the
// per-assistant snapshots and the hub-wide peer policy.
import { api } from './api';
import {
  mergeInfo,
  type FactChange,
  type HostInfo,
  type HostSettings,
  type HostTab,
  type InfoPart,
  type JobPatch,
  type PeerPatch,
  type PeerPolicy,
} from './hostinfo';
import { toast } from './store.svelte';

export const panel = $state({
  /** "hub" = Agent-hub (hub-wide), "assistant" = per host */
  scope: 'hub' as 'hub' | 'assistant',
  tab: 'chat' as HostTab,
  /** assistant picked in the panel (defaults to the open chat) */
  host: null as string | null,
  hosts: {} as Record<string, HostSettings>,
  /** sections waiting for the node, per host */
  refreshing: {} as Record<string, InfoPart[]>,
  /** connector switches sent, per host and name, until the node reports them */
  toggling: {} as Record<string, Record<string, { enabled: boolean; req?: string }>>,
  peers: null as PeerPolicy | null,
});

const timers: Record<string, ReturnType<typeof setTimeout>> = {};

export async function loadHost(name: string) {
  try {
    panel.hosts[name] = await api.hostSettings(name);
  } catch (e) {
    toast(String(e));
  }
}

/** A batch of sections pushed by a node (SSE "host_info"). */
export function onHostInfo(ev: { host: string; parts: HostInfo; req: string | null }) {
  const cur = panel.hosts[ev.host];
  if (cur) cur.info = mergeInfo(cur.info, ev.parts);
  const left = (panel.refreshing[ev.host] ?? []).filter((p) => !(p in ev.parts));
  panel.refreshing[ev.host] = left;
  const items = ev.parts.connectors?.items;
  const sent = panel.toggling[ev.host];
  if (items && sent) {
    // done: the node answered that switch, or reports the state it asked for
    for (const [name, t] of Object.entries(sent)) {
      const c = items.find((i) => i.name === name);
      if ((t.req && t.req === ev.req) || (c && !c.disabled === t.enabled)) delete sent[name];
    }
  }
  const kicked = ev.parts.schedules?.kicked;
  if (kicked && ev.req) toast(kicked.ok ? `${kicked.job} started on ${ev.host}` : `${kicked.job} did not start on ${ev.host}`);
  const done = ev.parts.schedules?.later_done;
  if (done && ev.req) {
    const verb = { edit: 'saved', run: 'sent now', delete: 'deleted' }[done.action];
    toast(done.ok ? `${done.id}: ${verb} on ${ev.host}` : `${done.id}: ${done.error ?? 'failed'} on ${ev.host}`);
  }
  const rejected = ev.parts.knowledge?.rejected;
  if (rejected && ev.req) toast(`${ev.host} refused the change: ${rejected}`);
}

export async function refresh(name: string, parts: InfoPart[]) {
  panel.refreshing[name] = [...new Set([...(panel.refreshing[name] ?? []), ...parts])];
  clearTimeout(timers[name]);
  // the node answers within seconds (mcp list up to 60 s); stop the spinner after that
  timers[name] = setTimeout(() => (panel.refreshing[name] = []), 75_000);
  try {
    await api.refreshHost(name, parts);
  } catch (e) {
    panel.refreshing[name] = [];
    toast(String(e));
  }
}

/** Switch an MCP server on or off for the assistant; the node writes its config, checks the
 * connectors again and reports them. The session applies it on restart. */
export async function toggleConnector(host: string, name: string, enabled: boolean) {
  panel.toggling[host] ??= {};
  const sent = panel.toggling[host];
  sent[name] = { enabled };
  panel.refreshing[host] = [...new Set([...(panel.refreshing[host] ?? []), 'connectors' as InfoPart])];
  clearTimeout(timers[host]);
  timers[host] = setTimeout(() => {
    panel.refreshing[host] = [];
    panel.toggling[host] = {};
  }, 75_000);
  try {
    const r = await api.toggleConnector(host, name, enabled);
    if (sent[name]) sent[name].req = r.req;
  } catch (e) {
    delete sent[name];
    panel.refreshing[host] = (panel.refreshing[host] ?? []).filter((p) => p !== 'connectors');
    toast(String(e));
  }
}

export async function runJob(name: string, job: string) {
  if (!confirm(`Run ${job} on ${name} now?`)) return;
  try {
    await api.runJob(name, job);
    toast(`${job}: sent to ${name}`);
  } catch (e) {
    toast(String(e));
  }
}

/** Edit, run now (once; it keeps its time) or delete a waiting hub-later prompt. */
export async function laterAction(name: string, id: string, action: 'edit' | 'run' | 'delete', patch: { when?: string; prompt?: string } = {}) {
  if (action === 'run' && !confirm(`Send ${id} to ${name} now? It still runs at its time.`)) return;
  if (action === 'delete' && !confirm(`Delete hub-later prompt ${id} on ${name}?`)) return;
  try {
    if (action === 'edit') await api.editLater(name, id, patch);
    else if (action === 'run') await api.runLater(name, id);
    else await api.deleteLater(name, id);
    toast(`${id}: sent to ${name}`);
  } catch (e) {
    toast(String(e));
  }
}

/** Save one scheduled job's model, effort and/or schedule; the hub sends them to the node. */
export async function setJob(name: string, job: string, patch: JobPatch) {
  try {
    const r = await api.putJob(name, job, patch);
    const cur = panel.hosts[name];
    if (cur) cur.jobs = r.jobs;
    toast(r.queued ? `${job}: sent to ${name}` : `${job}: no change`);
  } catch (e) {
    toast(String(e));
  }
}

export async function reloadRules(name: string) {
  if (!confirm(`Tell ${name} to re-read its rules now?`)) return;
  try {
    await api.reloadRules(name);
    toast(`Reload sent to ${name}`);
  } catch (e) {
    toast(String(e));
  }
}

/** A fact change goes to the assistant, which shows it in chat and applies it after a yes. */
export async function proposeFact(name: string, change: FactChange): Promise<boolean> {
  try {
    await api.proposeFact(name, change);
    toast(`Sent to ${name}: confirm the change in chat`);
    return true;
  } catch (e) {
    toast(String(e));
    return false;
  }
}

export async function loadPeers() {
  try {
    panel.peers = await api.peers();
  } catch (e) {
    toast(String(e));
  }
}

export function onPeers(p: PeerPolicy) {
  panel.peers = p;
}

export async function patchPeers(patch: PeerPatch) {
  try {
    const r = await api.putPeers(patch);
    panel.peers = r;
    if (r.dropped) toast(`Policy saved, ${r.dropped} queued peer message${r.dropped > 1 ? 's' : ''} dropped`);
  } catch (e) {
    toast(String(e));
  }
}
