<script lang="ts">
  import { Search, X } from '@lucide/svelte';
  import { api, type SearchHit } from '../lib/api';
  import { hitPlace } from '../lib/search';
  import { currentHost, openHit, store, toast } from '../lib/store.svelte';
  import { hostLabel } from '../lib/sidebar';
  import { clock } from '../lib/util';

  let q = $state('');
  let hits = $state<SearchHit[]>([]);
  let busy = $state(false);
  let error = $state('');
  let input: HTMLInputElement | undefined = $state();
  const host = $derived(currentHost());
  let seq = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  $effect(() => {
    if (store.search) {
      q = '';
      hits = [];
      error = '';
      setTimeout(() => input?.focus(), 0);
    }
  });

  function close() {
    clearTimeout(timer);
    seq++;
    busy = false;
    store.search = false;
  }

  // typing waits a moment; a late answer for an older query is dropped
  function run() {
    clearTimeout(timer);
    const term = q.trim();
    const mine = ++seq;
    if (!host || !term) {
      hits = [];
      error = '';
      busy = false;
      return;
    }
    const name = host.name;
    busy = true;
    timer = setTimeout(() => {
      api
        .search(name, term)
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

  function open(hit: SearchHit) {
    if (!host) return;
    const name = host.name;
    close();
    openHit(name, hit).catch((e) => toast(String(e)));
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Enter' && hits[0]) {
      e.preventDefault();
      open(hits[0]);
    } else if (e.key === 'Escape') close();
  }
</script>

{#if store.search && host}
  <div
    class="fixed inset-0 z-50 flex items-end justify-center bg-black/25 backdrop-blur-[1px] md:items-start md:pt-[14vh]"
    role="presentation"
    onclick={close}
  >
    <div
      class="safe-bottom flex max-h-[70vh] w-full max-w-lg flex-col overflow-hidden rounded-t-2xl border border-line bg-raised shadow-2xl md:rounded-2xl md:pb-0"
      role="dialog"
      aria-label="Search messages"
      tabindex="-1"
      onclick={(e) => e.stopPropagation()}
      onkeydown={onKey}
    >
      <div class="flex items-center gap-2 border-b border-line px-3.5">
        <Search size={14} class="shrink-0 text-mute" />
        <input
          bind:this={input}
          bind:value={q}
          oninput={run}
          placeholder={`Search ${hostLabel(host)}, all threads`}
          aria-label="Search messages"
          class="flex-1 bg-transparent py-3 text-[16px] outline-none md:text-[13px]"
        />
        <button class="rounded-md p-1 text-mute hover:bg-line/50" onclick={close} aria-label="Close search">
          <X size={14} />
        </button>
      </div>
      <div class="scroll-thin min-h-0 flex-1 overflow-y-auto p-1.5">
        {#each hits as hit (hit.id)}
          <button class="flex w-full flex-col gap-0.5 rounded-lg px-2.5 py-2 text-left hover:bg-accent-soft" onclick={() => open(hit)}>
            <span class="flex items-center gap-1.5 text-[11px] text-mute">
              <span class="truncate font-medium text-accent">{hitPlace(hit)}</span>
              <span class="shrink-0">· {hit.direction === 'out' ? host.name : 'you'}</span>
              <span class="ml-auto shrink-0 tabular-nums">{clock(hit.created_at)}</span>
            </span>
            <span class="line-clamp-2 text-[12.5px]">{hit.snippet}</span>
          </button>
        {:else}
          <p class="px-3 py-6 text-center text-[12px] text-mute">
            {#if error}{error}{:else if busy}Searching…{:else if q.trim()}No message matches.{:else}Type to search every thread of {hostLabel(host)}.{/if}
          </p>
        {/each}
      </div>
    </div>
  </div>
{/if}
