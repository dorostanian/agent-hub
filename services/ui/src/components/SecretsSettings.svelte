<script lang="ts">
  import { CircleAlert, KeyRound, Pencil, Plus, Trash2, X } from '@lucide/svelte';
  import { loadSecrets, removeSecret, saveSecret, secrets } from '../lib/secrets.svelte';
  import { secretProblem, type SecretItem } from '../lib/secrets';
  import { clock } from '../lib/util';

  // secrets this assistant holds on the hub: names and masked values only
  let { host }: { host: string } = $props();
  const list = $derived(secrets.byHost[host] as SecretItem[] | undefined);

  let form = $state<{ name: string; value: string; editing: boolean } | null>(null);
  let problem = $state('');
  let busy = $state(false);

  $effect(() => {
    loadSecrets(host);
  });

  function open(name = '') {
    form = { name, value: '', editing: name !== '' };
    problem = '';
  }

  async function save() {
    if (!form) return;
    problem = secretProblem(form.name, form.value);
    if (problem) return;
    busy = true;
    const ok = await saveSecret(host, form.name, form.value);
    busy = false;
    if (ok) form = null;
  }
</script>

<div>
  <div class="mb-2 flex items-start gap-2">
    <div class="min-w-0">
      <div class="text-[12.5px] font-medium">Secrets</div>
      <div class="text-[11px] text-mute">Kept on the hub for {host} only. Once saved, a value is never shown again.</div>
    </div>
    {#if !form}
      <button class="ml-auto flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-accent hover:bg-accent-soft" onclick={() => open()}>
        <Plus size={13} /> Add
      </button>
    {/if}
  </div>

  {#if form}
    <div class="mb-2 space-y-1.5 rounded-lg border border-line bg-raised p-2.5">
      <input
        class="w-full rounded-md border border-line bg-panel px-2 py-1 font-mono text-[11.5px] outline-none focus:border-accent/60 disabled:opacity-60"
        placeholder="GITHUB_TOKEN"
        aria-label="Secret name"
        autocomplete="off"
        autocapitalize="characters"
        spellcheck="false"
        disabled={form.editing}
        bind:value={form.name}
      />
      <input
        type="password"
        class="w-full rounded-md border border-line bg-panel px-2 py-1 font-mono text-[11.5px] outline-none focus:border-accent/60"
        placeholder="value"
        aria-label="Secret value"
        autocomplete="new-password"
        spellcheck="false"
        bind:value={form.value}
        onkeydown={(e) => e.key === 'Enter' && save()}
      />
      {#if problem}
        <div class="flex items-center gap-1 text-[11px] text-busy"><CircleAlert size={12} /> {problem}</div>
      {/if}
      <div class="flex justify-end gap-1.5 pt-0.5">
        <button class="flex items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-mute hover:bg-line/50" onclick={() => (form = null)}>
          <X size={12} /> Cancel
        </button>
        <button class="rounded-md bg-accent px-2.5 py-1 text-[11.5px] text-panel disabled:opacity-50" disabled={busy} onclick={save}>Save</button>
      </div>
    </div>
  {/if}

  {#if list}
    <div class="divide-y divide-line rounded-lg border border-line bg-raised">
      {#each list as s (s.name)}
        <div class="flex items-center gap-2 px-2.5 py-1.5">
          <KeyRound size={13} strokeWidth={1.75} class="shrink-0 text-accent" />
          <div class="min-w-0 flex-1">
            <div class="truncate font-mono text-[11.5px]">{s.name}</div>
            <div class="truncate font-mono text-[10px] text-mute">{s.masked}{#if s.updated_at} · {clock(s.updated_at)}{/if}</div>
          </div>
          <button class="shrink-0 rounded-md p-1 text-mute hover:bg-line/50 hover:text-ink" onclick={() => open(s.name)} aria-label="Replace {s.name}" title="Replace">
            <Pencil size={13} />
          </button>
          <button class="shrink-0 rounded-md p-1 text-mute hover:bg-line/50 hover:text-danger" onclick={() => removeSecret(host, s.name)} aria-label="Delete {s.name}" title="Delete">
            <Trash2 size={13} />
          </button>
        </div>
      {:else}
        <div class="px-2.5 py-1.5 text-[11px] text-mute">No secrets for {host} yet.</div>
      {/each}
    </div>
  {:else}
    <div class="h-12 animate-pulse rounded-lg bg-line/40"></div>
  {/if}
</div>
