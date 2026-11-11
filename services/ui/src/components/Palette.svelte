<script lang="ts">
  import { tick } from 'svelte';
  import { Bot, Hash, Monitor, Search } from '@lucide/svelte';
  import { api, type SearchHit } from '../lib/api';
  import { hostState } from '../lib/effort';
  import { hostLabel } from '../lib/sidebar';
  import { hitPlace, nextScope, type PaletteScope } from '../lib/search';
  import { currentHost, isTouch, labelOf, openHit, runCommand, select, setView, store, toast } from '../lib/store.svelte';
  import { clock } from '../lib/util';
  import Icon from './Icon.svelte';

  type Item = { key: string; group: string; label: string; hint: string; icon?: string; kind: 'cmd' | 'host' | 'agent' | 'thread'; run: () => void };

  let q = $state('');
  let hi = $state(0);
  let input: HTMLInputElement | undefined = $state();
  const host = $derived(currentHost());
  // items: the commands, assistants, threads and agents; messages: search across all assistants (Tab)
  let scope = $state<PaletteScope>('items');
  let hits = $state<SearchHit[]>([]);
  let busy = $state(false);
  let error = $state('');
  let seq = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const items = $derived.by(() => {
    const out: Item[] = [];
    for (const c of host?.commands ?? [])
      out.push({
        key: `c:${c.name}`, group: 'Commands', label: `/${c.name}`, hint: c.description, icon: c.icon, kind: 'cmd',
        run: () => {
          if (c.args) {
            store.palette = null;
            const ta = document.getElementById('composer-input') as HTMLTextAreaElement | null;
            if (ta) {
              ta.value = `/${c.name} `;
              ta.dispatchEvent(new Event('input'));
              ta.focus();
            }
          } else runCommand(c);
        },
      });
    if (store.palette === 'all') {
      store.hosts.forEach((h, i) =>
        out.push({ key: `h:${h.name}`, group: 'Assistants', label: hostLabel(h), hint: `${hostState(h)}${i < 9 ? ` · ⌘${i + 1}` : ''}`, kind: 'host', run: () => select(h.name) }),
      );
      if (host)
        for (const t of store.threads[host.name] ?? [])
          out.push({ key: `t:${t.id}`, group: 'Threads', label: t.title, hint: `${t.count} message${t.count === 1 ? '' : 's'}`, kind: 'thread', run: () => setView(host.name, t.id) });
      for (const a of host?.agents?.active ?? [])
        out.push({ key: `a:${a.id}`, group: 'Agents', label: a.description || a.id, hint: a.kind === 'scheduled' ? `scheduled · ${a.type}` : a.type, kind: 'agent', run: () => (store.agent = a.id) });
    }
    const s = q.toLowerCase().replace(/^\//, '');
    return s ? out.filter((i) => `${i.label} ${i.hint}`.toLowerCase().includes(s)) : out;
  });
  const count = $derived(scope === 'messages' ? hits.length : items.length);

  $effect(() => {
    void q;
    hi = 0;
  });
  $effect(() => {
    if (store.palette) {
      q = '';
      scope = 'items';
      hits = [];
      error = '';
      stop();
      setTimeout(() => input?.focus(), 0);
    }
  });

  function stop() {
    clearTimeout(timer);
    seq++;
    busy = false;
  }

  // typing waits a moment; a late answer for an older query is dropped
  function run() {
    clearTimeout(timer);
    const term = q.trim();
    const mine = ++seq;
    if (!term) {
      hits = [];
      error = '';
      busy = false;
      return;
    }
    busy = true;
    timer = setTimeout(() => {
      api
        .searchAll(term)
        .then((rows) => {
          if (mine === seq) {
            hits = rows;
            error = '';
          }
        })
        .catch((e) => {
          if (mine === seq) {
            hits = [];
            error = String(e);
          }
        })
        .finally(() => {
          if (mine === seq) busy = false;
        });
    }, 250);
  }

  function toggleScope() {
    scope = nextScope(scope);
    hi = 0;
    if (scope === 'messages') run();
    else stop();
  }

  function onInput() {
    if (scope === 'messages') run();
  }

  function go(i: Item | undefined) {
    if (!i) return;
    store.palette = null;
    i.run();
    // jumped to a thread or assistant: ready to type (not on phones, where focus pops the keyboard)
    if ((i.kind === 'thread' || i.kind === 'host') && !isTouch()) tick().then(() => document.getElementById('composer-input')?.focus());
  }

  function openSearchHit(hit: SearchHit) {
    store.palette = null;
    stop();
    openHit(hit.host, hit).catch((e) => toast(String(e)));
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = count || 1;
      hi = (hi + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
      document.getElementById(`pi${hi}`)?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (scope === 'messages') {
        if (hits[hi]) openSearchHit(hits[hi]);
      } else go(items[hi]);
    } else if (e.key === 'Tab') {
      e.preventDefault();
      toggleScope();
    } else if (e.key === 'Escape') store.palette = null;
  }
</script>

{#if store.palette}
  <div class="fixed inset-0 z-50 flex items-end justify-center bg-black/25 backdrop-blur-[1px] md:items-start md:pt-[14vh]" role="presentation" onclick={() => (store.palette = null)}>
    <div
      class="safe-bottom w-full max-w-lg overflow-hidden rounded-t-2xl border border-line bg-raised shadow-2xl md:rounded-2xl md:pb-0"
      role="dialog"
      aria-label="Command palette"
      tabindex="-1"
      onclick={(e) => e.stopPropagation()}
      onkeydown={onKey}
    >
      <div class="flex items-center gap-2 border-b border-line px-3.5">
        <Search size={14} class="text-mute" />
        <input
          bind:this={input}
          bind:value={q}
          oninput={onInput}
          placeholder={scope === 'messages' ? 'Search every message of every assistant…' : store.palette === 'all' ? 'Commands, assistants, threads, agents…' : `Commands for ${host?.name ?? ''}`}
          aria-label={scope === 'messages' ? 'Search all messages' : 'Command palette'}
          class="flex-1 bg-transparent py-3 text-[16px] outline-none md:text-[13px]"
        />
        <kbd class="hidden rounded border border-line px-1 text-[10px] text-mute md:inline">esc</kbd>
      </div>
      <div class="scroll-thin max-h-[55vh] overflow-y-auto p-1.5">
        {#if scope === 'messages'}
          {#each hits as hit, i (`${hit.host}:${hit.id}`)}
            <button
              id="pi{i}"
              class="flex w-full flex-col gap-0.5 rounded-lg px-2.5 py-2 text-left {i === hi ? 'bg-accent-soft' : ''}"
              onmouseenter={() => (hi = i)}
              onclick={() => openSearchHit(hit)}
            >
              <span class="flex items-center gap-1.5 text-[11px] text-mute">
                <span class="truncate font-medium text-accent">{hitPlace(hit)}</span>
                <span class="shrink-0">· {labelOf(hit.host)}</span>
                <span class="ml-auto shrink-0 tabular-nums">{clock(hit.created_at)}</span>
              </span>
              <span class="line-clamp-2 text-[12.5px]">{hit.snippet}</span>
            </button>
          {:else}
            <p class="px-3 py-6 text-center text-[12px] text-mute">
              {#if error}{error}{:else if busy}Searching…{:else if q.trim()}No message matches.{:else}Type to search every message.{/if}
            </p>
          {/each}
        {:else}
          {#each items as it, i (it.key)}
            {#if i === 0 || items[i - 1].group !== it.group}
              <div class="px-2.5 pt-2 pb-1 text-[10px] font-medium tracking-wider text-mute uppercase">{it.group}</div>
            {/if}
            <button
              id="pi{i}"
              class="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left {i === hi ? 'bg-accent-soft' : ''}"
              onmouseenter={() => (hi = i)}
              onclick={() => go(it)}
            >
              <span class="text-accent">
                {#if it.kind === 'cmd'}<Icon name={it.icon} />{:else if it.kind === 'host'}<Monitor size={14} />{:else if it.kind === 'thread'}<Hash size={14} />{:else}<Bot size={14} />{/if}
              </span>
              <span class="text-[12.5px] {it.kind === 'cmd' ? 'font-mono' : 'font-medium'}">{it.label}</span>
              <span class="truncate text-[11.5px] text-mute">{it.hint}</span>
            </button>
          {:else}
            <p class="px-3 py-6 text-center text-[12px] text-mute">Nothing matches.</p>
          {/each}
        {/if}
      </div>
      <div class="border-t border-line px-3.5 py-1.5 text-[11px] text-mute">
        Tab: {scope === 'items' ? 'search all messages' : 'back to commands'}
      </div>
    </div>
  </div>
{/if}
