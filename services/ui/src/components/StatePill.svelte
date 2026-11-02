<script lang="ts">
  import { BellDot, Bot, Hourglass } from '@lucide/svelte';
  import { pillLine, type HostLine } from '../lib/status';
  let {
    state,
    online = true,
    line = null,
    needsYou = 0,
  }: {
    state: string;
    online?: boolean;
    line?: HostLine | null;
    needsYou?: number;
  } = $props();
  // work in flight or waiting: the host line (as in the sidebar and status line) instead of the word
  const doing = $derived(online && line ? pillLine(line, state) : null);
  const label = $derived(online ? (doing?.text ?? state) : 'offline');
  const tone = $derived(
    !online
      ? 'text-mute bg-line/60'
      : state === 'busy' || state === 'working'
        ? 'text-busy bg-busy/15'
        : state === 'compacting'
          ? 'text-compact bg-compact/15'
          : state === 'idle'
            ? 'text-idle bg-idle/15'
            : state === 'waiting'
              ? 'text-mute bg-line/60'
            : 'text-mute bg-line/60',
  );
</script>

<span
  class="inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium {tone}"
  title={doing ? `${state}: ${doing.agents ? `${doing.agents} running · ` : ''}${doing.text}` : undefined}
>
  {#if online && state === 'waiting'}
    <Hourglass size={10} class="shrink-0" />
  {:else}
    <span class="relative flex size-1.5 shrink-0">
      {#if online && state !== 'idle' && state !== 'unknown'}
        <span class="absolute inline-flex size-full animate-ping rounded-full bg-current opacity-60"></span>
      {/if}
      <span class="relative inline-flex size-1.5 rounded-full bg-current"></span>
    </span>
  {/if}
  {#if doing}
    <!-- phones: no room next to the header buttons, keep the word (the drawer shows the title) -->
    <span class="sm:hidden">{state}</span>
    {#if doing.agents}<span class="hidden shrink-0 items-center gap-0.5 tabular-nums sm:flex" data-agents={doing.agents}>{doing.agents}<Bot size={11} /></span>{/if}
    {#if label}<span class="hidden max-w-[14rem] truncate sm:block">{label}</span>{/if}
    {#if doing.more}<span class="hidden shrink-0 opacity-70 sm:block">+{doing.more}</span>{/if}
  {:else}
    {label}
  {/if}
  {#if online && needsYou && (state === 'idle' || state === 'waiting')}
    <!-- idle but something waits on the user: a small bell next to the word -->
    <span class="text-busy" title={`${needsYou} waiting on you`} data-needs-you={needsYou}><BellDot size={10} /></span>
  {/if}
</span>
