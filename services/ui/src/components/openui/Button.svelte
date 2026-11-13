<script lang="ts">
  import { Check, MousePointerClick } from '@lucide/svelte';
  import { tone, useTap } from '../../lib/openui.svelte';
  import { tapState } from '../../lib/openuiTap';

  // a tap sends the action (or the label) once per message, like a hub-notify button
  let { props }: { props: { label?: string; action?: string; tone?: string } } = $props();
  const tap = useTap();
  const action = $derived(props.action ?? props.label ?? '');
  const st = $derived(tap ? tapState(tap.chosen, action) : 'dim');
</script>

<button
  type="button"
  class="flex w-fit items-center gap-1 rounded-full border px-2.5 py-1 text-[12px] transition-colors
    {st === 'chosen' ? 'border-accent bg-accent text-panel' : st === 'dim' ? 'border-line text-mute opacity-50' : `border-line bg-panel/60 hover:border-accent/60 ${tone(props.tone) || 'hover:text-accent'}`}
    disabled:cursor-default"
  disabled={st !== 'open'}
  title={action}
  onclick={(e) => (e.stopPropagation(), tap?.send(action))}
>
  {#if st === 'chosen'}<Check size={12} strokeWidth={2.25} />{:else}<MousePointerClick size={12} strokeWidth={1.75} class="opacity-70" />{/if}
  <span class="break-words">{props.label ?? ''}</span>
</button>
