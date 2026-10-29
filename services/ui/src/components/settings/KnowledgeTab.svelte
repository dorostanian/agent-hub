<script lang="ts">
  import { ArrowLeft, Hourglass, Pencil, Plus, Search, Send, Trash2, X } from '@lucide/svelte';
  import { untrack } from 'svelte';
  import {
    ago,
    FACT_TYPES,
    factChange,
    factFile,
    factForm,
    factLabel,
    factProblem,
    factTypes,
    filterFacts,
    type Fact,
    type FactForm,
    type HostSettings,
  } from '../../lib/hostinfo';
  import { panel, proposeFact, refresh } from '../../lib/settings.svelte';
  import { store } from '../../lib/store.svelte';
  import InfoHead from './InfoHead.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const k = $derived(s.info.knowledge);
  const facts = $derived(k?.facts ?? null);
  const proposals = $derived(k?.proposals ?? []);
  const busy = $derived(panel.refreshing[s.host]?.includes('knowledge') ?? false);

  let type = $state('');
  let query = $state('');
  /** file of the fact open, or null for the list */
  let open = $state<string | null>(null);
  /** the edit form: `file` null = a new fact */
  let edit = $state<{ file: string | null; form: FactForm; fileTouched: boolean } | null>(null);
  let sending = $state(false);

  // the listing lives on the hub for 10 minutes only: fetch it once when the tab opens
  let asked = '';
  $effect(() => {
    const host = s.host;
    if (facts === null && asked !== host) {
      asked = host;
      untrack(() => refresh(host, ['knowledge']));
    }
  });
  // another host picked: back to its list
  let shownHost = '';
  $effect(() => {
    if (s.host !== shownHost) {
      shownHost = s.host;
      untrack(() => ((open = null), (edit = null), (type = ''), (query = '')));
    }
  });

  const shown = $derived(facts ? filterFacts(facts, type, query) : []);
  const types = $derived(facts ? factTypes(facts) : []);
  const fact = $derived(facts?.find((f) => f.file === open) ?? null);
  const pendingFor = (file: string) => proposals.filter((p) => p.file === file);
  const before = $derived(edit?.file ? (facts?.find((f) => f.file === edit!.file) ?? null) : null);
  const change = $derived(edit ? factChange(before, edit.form) : null);
  const problem = $derived(edit ? factProblem(edit.form, !edit.file) : '');
  const typeOptions = $derived([...new Set([...FACT_TYPES, ...types.map(([t]) => t).filter((t) => t !== 'other')])]);

  const field = 'w-full rounded-md border border-line bg-panel px-2 py-1 text-[12px] outline-none focus:border-accent/60';
  const chip = 'inline-flex items-center gap-0.5 rounded px-1.5 py-px text-[10px]';
  const TYPE_TONE: Record<string, string> = {
    user: 'bg-accent-soft text-accent',
    feedback: 'bg-busy/15 text-busy',
    project: 'bg-idle/15 text-idle',
    reference: 'bg-line/70 text-mute',
  };

  function startEdit(f: Fact | null) {
    edit = { file: f?.file ?? null, form: factForm(f), fileTouched: false };
    if (!f && k?.sections?.length) edit.form.section = k.sections[k.sections.length - 1];
  }

  function onTitle() {
    if (edit && !edit.file && !edit.fileTouched) edit.form.file = factFile(edit.form.title);
  }

  async function send() {
    if (!edit || !change || problem) return;
    sending = true;
    const ok = await proposeFact(s.host, change);
    sending = false;
    if (ok) {
      open = edit.file;
      edit = null;
    }
  }

  async function remove(f: Fact) {
    if (!confirm(`Ask ${s.host} to move "${factLabel(f)}" to the trash? It asks you to confirm in chat first.`)) return;
    const c = factChange(f, factForm(f), 'delete');
    if (c) await proposeFact(s.host, c);
  }
</script>

<InfoHead name={s.host} title="Knowledge" parts={['knowledge']} at={k?.at} hint="memory facts, on the hub 10 min" />

{#if proposals.length}
  <div class="mb-2.5 rounded-lg border border-busy/40 bg-busy/5 px-2.5 py-2">
    <div class="flex items-center gap-1.5 text-[11.5px] font-medium text-busy">
      <Hourglass size={12} /> Waiting for your confirmation in chat
    </div>
    {#each proposals as p (p.id)}
      <div class="mt-1 flex items-baseline gap-1.5 text-[11px]">
        <span class="{chip} shrink-0 bg-busy/15 text-busy">{p.op}</span>
        <span class="min-w-0 flex-1 truncate" title={p.summary}>{p.summary}</span>
        <span class="shrink-0 font-mono text-[10px] text-mute">{p.id}</span>
      </div>
    {/each}
  </div>
{/if}

{#if facts === null}
  <Notice>
    {#if busy}Loading the facts from {s.host}…{:else if k?.count}{k.count} facts on this host. Not kept on the hub: tap Refresh to view them for 10 minutes.{:else}No knowledge data yet. Tap Refresh.{/if}
  </Notice>
{:else if edit}
  {@const adding = !edit.file}
  <div class="rounded-lg border border-line bg-raised p-2.5">
    <div class="mb-2 flex items-center gap-1.5">
      <span class="text-[12px] font-medium">{adding ? 'New fact' : `Edit ${before ? factLabel(before) : edit.file}`}</span>
      <button class="ml-auto rounded p-0.5 text-mute hover:bg-line/50" onclick={() => (edit = null)} aria-label="Cancel"><X size={14} /></button>
    </div>
    <div class="space-y-2">
      <label class="block">
        <span class="mb-0.5 block text-[10.5px] text-mute">Title (index line)</span>
        <input class={field} bind:value={edit.form.title} oninput={onTitle} maxlength="100" placeholder="e.g. Dentist" />
      </label>
      {#if adding}
        <label class="block">
          <span class="mb-0.5 block text-[10.5px] text-mute">File</span>
          <input
            class="{field} font-mono"
            bind:value={edit.form.file}
            oninput={() => edit && (edit.fileTouched = true)}
            maxlength="104"
            placeholder="dentist.md"
            autocapitalize="off"
            autocomplete="off"
            spellcheck="false"
          />
        </label>
      {/if}
      <div class="flex gap-2">
        <label class="block flex-1">
          <span class="mb-0.5 block text-[10.5px] text-mute">Type</span>
          <select class={field} bind:value={edit.form.type}>
            {#each typeOptions as t (t)}<option value={t}>{t}</option>{/each}
          </select>
        </label>
        {#if adding && k?.sections?.length}
          <label class="block flex-1">
            <span class="mb-0.5 block text-[10.5px] text-mute">Index section</span>
            <select class={field} bind:value={edit.form.section}>
              {#each k.sections as sec (sec)}<option value={sec}>{sec}</option>{/each}
              <option value="">end of index</option>
            </select>
          </label>
        {/if}
      </div>
      <label class="block">
        <span class="mb-0.5 block text-[10.5px] text-mute">Description (when the fact matters)</span>
        <textarea class="{field} resize-y" rows="2" bind:value={edit.form.description} maxlength="1000"></textarea>
      </label>
      <label class="block">
        <span class="mb-0.5 block text-[10.5px] text-mute">Index hook (short line in MEMORY.md, default: description)</span>
        <input class={field} bind:value={edit.form.hook} maxlength="300" />
      </label>
      <label class="block">
        <span class="mb-0.5 block text-[10.5px] text-mute">Fact</span>
        <textarea class="{field} scroll-thin resize-y font-mono text-[11px] leading-relaxed" rows="9" bind:value={edit.form.body} maxlength="30000"></textarea>
      </label>
    </div>
    <div class="mt-2.5 flex items-center gap-2">
      <span class="min-w-0 flex-1 text-[10.5px] {problem ? 'text-danger' : 'text-mute'}">
        {problem || (change ? `${s.host} shows you the change in chat and saves it after your yes.` : 'Nothing changed yet.')}
      </span>
      <button class="rounded-md px-2 py-1 text-[11.5px] text-mute hover:bg-line/50" onclick={() => (edit = null)}>Cancel</button>
      <button
        class="flex shrink-0 items-center gap-1 rounded-md bg-accent px-2.5 py-1 text-[11.5px] text-white hover:opacity-90 disabled:opacity-40"
        disabled={!change || !!problem || sending}
        onclick={send}
      ><Send size={12} /> Send for confirmation</button>
    </div>
  </div>
{:else if fact}
  {@const waiting = pendingFor(fact.file)}
  <button class="mb-2 flex items-center gap-1 text-[11.5px] text-accent hover:underline" onclick={() => (open = null)}>
    <ArrowLeft size={12} /> All facts
  </button>
  <div class="rounded-lg border border-line bg-raised p-2.5">
    <div class="flex items-start gap-2">
      <div class="min-w-0 flex-1">
        <div class="text-[12.5px] font-medium">{factLabel(fact)}</div>
        <div class="mt-1 flex flex-wrap gap-1">
          <span class="{chip} {TYPE_TONE[fact.type ?? ''] ?? 'bg-line/60 text-mute'}">{fact.type ?? 'no type'}</span>
          <span class="{chip} bg-line/60 font-mono text-mute">{fact.file}</span>
          {#if fact.section}<span class="{chip} bg-line/60 text-mute">{fact.section}</span>{/if}
          {#if !fact.title}<span class="{chip} bg-busy/15 text-busy">not in index</span>{/if}
        </div>
      </div>
      <div class="flex shrink-0 gap-1">
        <button
          class="flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-[11px] text-accent hover:bg-accent-soft disabled:opacity-40"
          disabled={fact.body === null}
          onclick={() => startEdit(fact)}
        ><Pencil size={11} /> Edit</button>
        <button
          class="flex items-center rounded-md border border-line px-1.5 py-0.5 text-mute hover:border-danger/40 hover:text-danger"
          onclick={() => remove(fact)}
          aria-label="Delete"
          title="Move to trash (after your confirmation in chat)"
        ><Trash2 size={12} /></button>
      </div>
    </div>
    {#if waiting.length}
      {#each waiting as p (p.id)}
        <div class="mt-2 flex items-center gap-1.5 rounded-md bg-busy/10 px-2 py-1 text-[11px] text-busy">
          <Hourglass size={11} class="shrink-0" /> <span class="min-w-0 flex-1 truncate">{p.op}: waiting for confirmation</span>
          <span class="font-mono text-[10px]">{p.id}</span>
        </div>
      {/each}
    {/if}
    <div class="mt-2 text-[11.5px] leading-snug text-ink/85">{fact.description}</div>
    {#if fact.hook && fact.hook !== fact.description}
      <div class="mt-1 text-[10.5px] text-mute">Index: {fact.hook}</div>
    {/if}
    {#if fact.body === null}
      <div class="mt-2 text-[11px] text-mute">Too large to show here ({Math.ceil(fact.bytes / 1024)} KB). Ask the assistant in chat.</div>
    {:else}
      <pre class="scroll-thin mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-words border-t border-line pt-2 font-mono text-[10.5px] leading-relaxed text-ink/85">{fact.body}</pre>
    {/if}
    <div class="mt-1.5 text-[10px] text-mute">changed {ago(fact.modified, store.now)}</div>
  </div>
{:else}
  <div class="mb-2 flex items-center gap-1.5">
    <div class="relative min-w-0 flex-1">
      <Search size={12} class="pointer-events-none absolute top-1/2 left-2 -translate-y-1/2 text-mute" />
      <input class="{field} pl-6" type="search" bind:value={query} placeholder="Search {facts.length} facts" aria-label="Search facts" />
    </div>
    <button
      class="flex shrink-0 items-center gap-1 rounded-md border border-line px-2 py-1 text-[11.5px] text-accent hover:bg-accent-soft"
      onclick={() => startEdit(null)}
    ><Plus size={12} /> Add</button>
  </div>
  {#if types.length > 1}
    <div class="mb-2 flex flex-wrap gap-1" role="radiogroup" aria-label="Type">
      {#each [['', facts.length] as [string, number], ...types] as [t, n] (t)}
        <button
          role="radio"
          aria-checked={type === t}
          class="rounded-full border px-2 py-px text-[10.5px] transition-colors
            {type === t ? 'border-accent/50 bg-accent-soft text-accent' : 'border-line text-mute hover:text-ink'}"
          onclick={() => (type = t)}
        >{t || 'all'} <span class="opacity-70">{n}</span></button>
      {/each}
    </div>
  {/if}
  {#if !shown.length}
    <Notice>{facts.length ? 'No fact matches.' : 'No facts on this host yet.'}</Notice>
  {:else}
    <div class="divide-y divide-line rounded-lg border border-line bg-raised">
      {#each shown as f (f.file)}
        {@const waiting = pendingFor(f.file).length}
        <button class="block w-full px-2.5 py-1.5 text-left hover:bg-line/30" onclick={() => (open = f.file)}>
          <div class="flex items-center gap-1.5">
            <span class="min-w-0 flex-1 truncate text-[12px]">{factLabel(f)}</span>
            {#if waiting}<span class="{chip} bg-busy/15 text-busy"><Hourglass size={9} /> waiting</span>{/if}
            <span class="{chip} {TYPE_TONE[f.type ?? ''] ?? 'bg-line/60 text-mute'}">{f.type ?? 'no type'}</span>
          </div>
          <div class="line-clamp-2 text-[10.5px] leading-snug text-mute">{f.description}</div>
        </button>
      {/each}
    </div>
  {/if}
  <div class="mt-2 text-[10.5px] leading-snug text-mute">
    Edits here go to the assistant first: it shows you the exact change in chat and saves it after your yes. Asking in chat ("remember …", "forget …") works too.
  </div>
{/if}
