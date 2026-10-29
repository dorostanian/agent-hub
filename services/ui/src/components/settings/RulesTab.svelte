<script lang="ts">
  import { ArrowDown, ArrowUp, ChevronRight, GitBranch, RotateCcw } from '@lucide/svelte';
  import type { HostSettings } from '../../lib/hostinfo';
  import { reloadRules } from '../../lib/settings.svelte';
  import InfoHead from './InfoHead.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const r = $derived(s.info.rules);
  const sh = $derived(r?.shared);
  const chip = 'inline-flex items-center gap-0.5 rounded px-1.5 py-px text-[10px]';
</script>

<InfoHead name={s.host} title="Rules" parts={['rules']} at={r?.at} hint="read only for now" />
{#if !r}
  <Notice>No rules data yet. Tap Refresh.</Notice>
{:else}
  <details class="group rounded-lg border border-line bg-raised" open>
    <summary class="flex cursor-pointer list-none items-center gap-1.5 px-2.5 py-2">
      <ChevronRight size={13} class="shrink-0 text-mute transition-transform group-open:rotate-90" />
      <span class="text-[12px] font-medium">rules.md</span>
      <span class="text-[10.5px] text-mute">shared</span>
      <span class="ml-auto flex flex-wrap justify-end gap-1">
        {#if sh?.sha}<span class="{chip} bg-line/60 font-mono text-mute"><GitBranch size={10} />{sh.sha}</span>{/if}
        {#if sh?.dirty}<span class="{chip} bg-busy/15 text-busy">edited</span>{/if}
        {#if sh?.ahead}<span class="{chip} bg-accent-soft text-accent"><ArrowUp size={10} />{sh.ahead}</span>{/if}
        {#if sh?.behind}<span class="{chip} bg-busy/15 text-busy"><ArrowDown size={10} />{sh.behind}</span>{/if}
      </span>
    </summary>
    <pre class="scroll-thin max-h-72 overflow-auto whitespace-pre-wrap break-words border-t border-line px-2.5 py-2 font-mono text-[10.5px] leading-relaxed text-ink/85">{sh?.text ?? '(missing)'}</pre>
  </details>

  <details class="group mt-2 rounded-lg border border-line bg-raised">
    <summary class="flex cursor-pointer list-none items-center gap-1.5 px-2.5 py-2">
      <ChevronRight size={13} class="shrink-0 text-mute transition-transform group-open:rotate-90" />
      <span class="text-[12px] font-medium">rules.local.md</span>
      <span class="text-[10.5px] text-mute">personal, this host only</span>
      <span class="ml-auto text-[10.5px] text-mute">{r.local?.exists ? `${Math.ceil((r.local.bytes || 0) / 1024)} KB` : 'none'}</span>
    </summary>
    <div class="border-t border-line px-2.5 py-2">
      {#if r.local_text}
        <pre class="scroll-thin max-h-72 overflow-auto whitespace-pre-wrap break-words font-mono text-[10.5px] leading-relaxed text-ink/85">{r.local_text}</pre>
      {:else if r.local?.exists}
        <div class="text-[11px] text-mute">Not kept on the hub. Tap Refresh to view it for 10 minutes.</div>
      {:else}
        <div class="text-[11px] text-mute">No rules.local.md on this host.</div>
      {/if}
    </div>
  </details>

  <div class="mt-3 flex items-center gap-2">
    <span class="flex-1 text-[10.5px] text-mute">Sends <code class="font-mono">[web] [rules] re-read</code> to the session.</span>
    <button
      class="flex shrink-0 items-center gap-1 rounded-md border border-line px-2 py-1 text-[11.5px] text-accent hover:bg-accent-soft"
      onclick={() => reloadRules(s.host)}
    ><RotateCcw size={12} /> Reload rules</button>
  </div>
{/if}
