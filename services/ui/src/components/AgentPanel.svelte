<script lang="ts">
  import { Bot, CircleStop, Clock, MessageSquare, Send, Terminal, X } from '@lucide/svelte';
  import { control, currentHost, store } from '../lib/store.svelte';
  import { clock, elapsed } from '../lib/util';

  const host = $derived(currentHost());
  const agent = $derived(
    [...(host?.agents?.active ?? []), ...(host?.agents?.finished ?? [])].find((a) => a.id === store.agent),
  );
  let text = $state('');
  let body: HTMLDivElement | undefined = $state();

  $effect(() => {
    void agent?.tail.length;
    if (body) body.scrollTop = body.scrollHeight;
  });

  function stop() {
    if (agent && confirm(`Stop agent "${agent.description}"?`)) control('stop_agent', { agent_id: agent.id });
  }
  function tell(e: Event) {
    e.preventDefault();
    if (!agent || !text.trim()) return;
    control('tell_agent', { agent_id: agent.id, text });
    text = '';
  }
</script>

{#if store.agent}
  <div class="fixed inset-0 z-30 bg-black/20 md:bg-transparent" role="presentation" onclick={() => (store.agent = null)}></div>
  <section class="safe-top fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-line bg-panel shadow-xl md:w-[440px]">
    <div class="flex items-start gap-2 border-b border-line px-4 py-3">
      {#if agent?.kind === 'scheduled'}
        <Clock size={16} class="mt-0.5 shrink-0 text-mute" />
      {:else}
        <Bot size={16} class="mt-0.5 shrink-0 text-accent" />
      {/if}
      <div class="min-w-0 flex-1">
        <div class="text-[13px] font-semibold">{agent?.description ?? store.agent}</div>
        {#if agent}
          <div class="mt-0.5 text-[11px] text-mute">
            {agent.kind === 'scheduled' ? 'scheduled · ' : ''}{agent.type} · {agent.finished ? 'finished' : `running ${elapsed(agent.started_at, store.now)}`}
            · <span class="font-mono">{agent.id}</span>
          </div>
        {:else}
          <div class="mt-0.5 text-[11px] text-mute">No longer listed</div>
        {/if}
      </div>
      <button class="rounded-md p-1 text-mute hover:bg-line/50" onclick={() => (store.agent = null)} aria-label="Close"><X size={16} /></button>
    </div>

    <div bind:this={body} class="scroll-thin flex-1 space-y-2 overflow-y-auto px-4 py-3">
      {#each agent?.tail ?? [] as item, i (i)}
        <div class="flex gap-2 text-[12px]">
          <span class="mt-0.5 shrink-0 text-mute">
            {#if item.kind === 'tool'}<Terminal size={12} />{:else if item.kind === 'text'}<MessageSquare size={12} />{:else}<span class="font-mono text-[10px]">↳</span>{/if}
          </span>
          <div class="min-w-0 flex-1">
            <div
              class="whitespace-pre-wrap break-words
                {item.kind === 'tool' ? 'font-mono text-[11px] text-accent' : item.kind === 'result' ? 'font-mono text-[10.5px] text-mute' : ''}"
            >{item.text}</div>
            {#if item.at}<div class="text-[10px] text-mute/70">{clock(item.at)}</div>{/if}
          </div>
        </div>
      {:else}
        <p class="text-[12px] text-mute">No transcript activity yet.</p>
      {/each}
    </div>

    {#if agent && !agent.finished}
      <div class="safe-bottom border-t border-line px-3 pt-2">
        <form class="flex items-center gap-1.5" onsubmit={tell}>
          <input
            bind:value={text}
            placeholder="Message this agent…"
            class="min-w-0 flex-1 rounded-lg border border-line bg-raised px-3 py-2 text-[13px] outline-none focus:border-accent/60"
          />
          <button class="rounded-lg bg-accent p-2 text-panel disabled:opacity-40" disabled={!text.trim()} aria-label="Send to agent"><Send size={14} /></button>
          <button type="button" class="flex items-center gap-1 rounded-lg px-2.5 py-2 text-[12px] text-danger hover:bg-danger/10" onclick={stop}>
            <CircleStop size={14} /> Stop
          </button>
        </form>
      </div>
    {/if}
  </section>
{/if}
