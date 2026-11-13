<script lang="ts">
  import { Check, ChevronRight } from '@lucide/svelte';
  import type { Snippet } from 'svelte';
  import { useTap } from '../../lib/openui.svelte';
  import { tapState } from '../../lib/openuiTap';

  let { props, renderNode }: { props: { title?: string | unknown[]; children?: unknown; action?: string }; renderNode: Snippet<[unknown]> } = $props();
  // with an action, a tap on the card sends it once per message, like a button
  const tap = useTap();
  const st = $derived(props.action ? (tap ? tapState(tap.chosen, props.action) : 'dim') : null);
  // Card([...]) with no title: the array is the children
  const title = $derived(Array.isArray(props.title) ? undefined : props.title);
  const children = $derived(Array.isArray(props.title) ? props.title : props.children);
  const press = () => st === 'open' && tap?.send(props.action!);
</script>

{#snippet body()}
  {#if title || st}
    <div class="mb-1 flex items-center gap-1 text-[12.5px] font-medium">
      <span class="min-w-0 flex-1">{title ?? ''}</span>
      {#if st === 'chosen'}<Check size={13} strokeWidth={2.25} class="shrink-0 text-accent" />{:else if st === 'open'}<ChevronRight size={13} class="shrink-0 text-mute" />{/if}
    </div>
  {/if}
  {#if children}<div class="flex flex-col gap-1.5">{@render renderNode(children)}</div>{/if}
{/snippet}

{#if st}
  <div
    role="button"
    tabindex={st === 'open' ? 0 : -1}
    aria-disabled={st !== 'open'}
    title={props.action}
    class="rounded-xl border px-3 py-2 text-left transition-colors
      {st === 'chosen' ? 'border-accent/70 bg-accent/10' : st === 'dim' ? 'border-line bg-panel/60 opacity-50' : 'cursor-pointer border-line bg-panel/60 hover:border-accent/60 active:bg-accent/10'}"
    onclick={press}
    onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), press())}
  >
    {@render body()}
  </div>
{:else}
  <div class="rounded-xl border border-line bg-panel/60 px-3 py-2">{@render body()}</div>
{/if}
