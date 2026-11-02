// Secrets of each assistant, kept here so the tab keeps them while it is open. Values never
// come back from the hub: a saved secret is only its name and masked value.
import { api } from './api';
import { toast } from './store.svelte';
import type { SecretItem } from './secrets';

export const secrets = $state({ byHost: {} as Record<string, SecretItem[]> });

export async function loadSecrets(host: string) {
  try {
    secrets.byHost[host] = (await api.hostSecrets(host)).items;
  } catch (e) {
    toast(String(e));
  }
}

/** Add or replace one secret of the assistant; true when the hub kept it. */
export async function saveSecret(host: string, name: string, value: string): Promise<boolean> {
  try {
    const item = await api.putHostSecret(host, name, value);
    const rest = (secrets.byHost[host] ?? []).filter((s) => s.name !== item.name);
    secrets.byHost[host] = [...rest, item].sort((a, b) => a.name.localeCompare(b.name));
    return true;
  } catch (e) {
    toast(String(e));
    return false;
  }
}

export async function removeSecret(host: string, name: string) {
  if (!confirm(`Delete ${name} from ${host}?`)) return;
  try {
    await api.deleteHostSecret(host, name);
    secrets.byHost[host] = (secrets.byHost[host] ?? []).filter((s) => s.name !== name);
  } catch (e) {
    toast(String(e));
  }
}
