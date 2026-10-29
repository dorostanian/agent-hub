<script lang="ts">
  import { ArrowDown, ArrowUp, Plus, Trash2 } from '@lucide/svelte';
  import { api } from '../lib/api';
  import { store, toast } from '../lib/store.svelte';
  import type { AppLink } from '../lib/types';
  import AppIcon, { APP_ICONS } from './AppIcon.svelte';

  let draft = $state<AppLink[]>(structuredClone($state.snapshot(store.links)));
  let saving = $state(false);
  const validUrl = (u: string) => /^https?:\/\/\S+$/.test(u.trim());
  const valid = $derived(draft.every((l) => l.name.trim() && validUrl(l.url)));
  const field = 'w-full rounded-md border border-line bg-panel px-2 py-1 text-[12px] outline-none focus:border-accent/60';

  function move(i: number, d: number) {
    const j = i + d;
    if (j < 0 || j >= draft.length) return;
    [draft[i], draft[j]] = [draft[j], draft[i]];
  }
  async function save() {
    saving = true;
    try {
      const links = draft.map((l) => ({ name: l.name.trim(), url: l.url.trim(), icon: l.icon || 'globe' }));
      store.links = await api.putLinks(links);
      draft = structuredClone($state.snapshot(store.links));
      toast('Apps saved');
    } catch (e) {
      toast(String(e));
    }
    saving = false;
  }
</script>

<div>
  <div class="mb-2 flex items-center">
    <div>
      <div class="text-[12.5px] font-medium">Apps</div>
      <div class="text-[11px] text-mute">Quick links in the sidebar, shared by all devices.</div>
    </div>
    <button class="ml-auto flex items-center gap-1 rounded-md px-2 py-1 text-[12px] text-accent hover:bg-accent-soft" onclick={() => draft.push({ name: '', url: 'https://', icon: 'globe' })}>
      <Plus size={13} /> Add
    </button>
  </div>
  <div class="space-y-2">
    {#each draft as l, i (i)}
      <div class="space-y-1.5 rounded-lg border border-line bg-raised p-2.5">
        <div class="flex items-center gap-1.5">
          <span class="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent"><AppIcon name={l.icon} size={14} /></span>
          <select class="w-20 shrink-0 rounded-md border border-line bg-panel px-1.5 py-1 text-[12px] outline-none focus:border-accent/60" bind:value={l.icon} aria-label="Icon">
            {#each APP_ICONS as n (n)}<option value={n}>{n}</option>{/each}
          </select>
          <input class="{field} min-w-0 {l.name.trim() ? '' : 'border-danger/60'}" bind:value={l.name} placeholder="Name" aria-label="Name" />
          <button class="rounded p-1 text-mute hover:text-ink" onclick={() => move(i, -1)} aria-label="Up"><ArrowUp size={13} /></button>
          <button class="rounded p-1 text-mute hover:text-ink" onclick={() => move(i, 1)} aria-label="Down"><ArrowDown size={13} /></button>
          <button class="rounded p-1 text-mute hover:text-danger" onclick={() => draft.splice(i, 1)} aria-label="Delete"><Trash2 size={13} /></button>
        </div>
        <input class="{field} font-mono {validUrl(l.url) ? '' : 'border-danger/60'}" bind:value={l.url} placeholder="https://…" aria-label="URL" />
      </div>
    {:else}
      <p class="text-[11.5px] text-mute">No apps yet.</p>
    {/each}
  </div>
  <div class="mt-2 flex items-center gap-2">
    {#if !valid}<span class="text-[11px] text-danger">Each app needs a name and an http(s) URL</span>{/if}
    <button class="ml-auto rounded-lg bg-accent px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-40" disabled={!valid || saving} onclick={save}>Save apps</button>
  </div>
</div>
