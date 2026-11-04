<script lang="ts">
  import { ChevronDown, ChevronUp, ScrollText } from '@lucide/svelte';
  import { currentHost, store, viewOf } from '../lib/store.svelte';
  import { summaryOf } from '../lib/threads';
  import { clock } from '../lib/util';

  // the thread's summary under the status line: a short paragraph the assistant keeps on the
  // latest ~50 messages (hub-thread summary); two lines, a tap shows all of a longer one
  const host = $derived(currentHost());
  const view = $derived(host ? viewOf(host.name) : 'all');
  const thread = $derived(host && typeof view === 'number' ? store.threads[host.name]?.find((t) => t.id === view) : undefined);
  const s = $derived(summaryOf(thread));
  const tid = $derived(thread?.id);

  let open = $state(false);
  // the two-line text is cut off (only measured while collapsed)
  let long = $state(false);
  $effect(() => {
    void tid;
    open = false;
  });

  // `text`: measured again when the summary changes (the clamped box keeps its size)
  function fits(node: HTMLElement, text: string) {
    const check = () => {
      if (!open) long = node.scrollHeight > node.clientHeight + 1;
    };
    const ro = new ResizeObserver(check);
    ro.observe(node);
    check();
    void text;
    return { update: check, destroy: () => ro.disconnect() };
  }
</script>

{#if s}
  <div class="shrink-0 px-3 md:px-6" data-thread-summary>
    <div class="mx-auto max-w-3xl">
      <button
        class="flex w-full min-w-0 items-start gap-1.5 pb-1 text-left text-[11px] leading-snug text-mute/90 {long || open ? 'hover:text-ink' : 'cursor-default'}"
        onclick={() => (long || open) && (open = !open)}
        aria-expanded={long || open ? open : undefined}
        title={long && !open ? 'Show the whole summary' : undefined}
      >
        <ScrollText size={11} class="mt-[2px] shrink-0 opacity-70" aria-label="Summary" />
        <span class="min-w-0 flex-1 break-words {open ? 'scroll-thin max-h-[30dvh] overflow-y-auto' : 'line-clamp-2'}" use:fits={s.text}>{s.text}</span>
        {#if s.at}
          <time class="mt-px shrink-0 text-[10px] tabular-nums opacity-60" datetime={s.at} title={new Date(s.at).toLocaleString()}>updated {clock(s.at)}</time>
        {/if}
        {#if long || open}
          {#if open}<ChevronUp size={11} class="mt-[2px] shrink-0" />{:else}<ChevronDown size={11} class="mt-[2px] shrink-0" />{/if}
        {/if}
      </button>
    </div>
  </div>
{/if}
