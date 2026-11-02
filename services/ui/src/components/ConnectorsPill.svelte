<script lang="ts">
  import { Plug, TriangleAlert } from '@lucide/svelte';
  import type { ConnectorAlert } from '../lib/hostinfo';
  import { panel } from '../lib/settings.svelte';
  import { store } from '../lib/store.svelte';

  // connectors the host's last check found failing or could not check
  let { alerts }: { alerts: ConnectorAlert[] } = $props();
  const failing = $derived(alerts.some((a) => a.health === 'failing'));

  let btn: HTMLButtonElement | undefined = $state();
  let pop: HTMLDivElement | undefined = $state();
  let pos = $state({ top: 0, left: 0 });
  const W = 240;

  // same top-layer popover as the usage chip: under the chip, inside the viewport
  function place(e: ToggleEvent) {
    if (e.newState !== 'open' || !btn) return;
    const b = btn.getBoundingClientRect();
    pos = { top: Math.round(b.bottom + 6), left: Math.round(Math.max(8, Math.min(b.left, innerWidth - W - 8))) };
  }

  function open() {
    pop?.hidePopover();
    panel.scope = 'assistant';
    panel.tab = 'connectors';
    store.settings = true;
  }
</script>

<button
  bind:this={btn}
  popovertarget="connectors-pop"
  class="flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] tabular-nums hover:bg-line/40
    {failing ? 'border-danger/40 bg-danger/10 text-danger' : 'border-busy/40 bg-busy/10 text-busy'}"
  aria-label={`${alerts.length} connectors need a look`}
>
  <TriangleAlert size={11} />
  <span>{alerts.length}</span>
  <span class="hidden md:inline">{alerts.length === 1 ? 'connector' : 'connectors'}</span>
</button>

<div
  bind:this={pop}
  id="connectors-pop"
  popover="auto"
  onbeforetoggle={place}
  class="m-0 rounded-lg border border-line bg-raised p-2.5 text-[11px] text-ink shadow-lg"
  style="inset: auto; width: {W}px"
  style:top="{pos.top}px"
  style:left="{pos.left}px"
>
  <div class="mb-1.5 text-[10.5px] font-medium tracking-wide text-mute uppercase">Connectors</div>
  <div class="scroll-thin max-h-[50dvh] space-y-1.5 overflow-y-auto">
    {#each alerts as a (a.name)}
      <div class="flex items-start gap-1.5">
        <span class="mt-1 size-2 shrink-0 rounded-full {a.health === 'failing' ? 'bg-danger' : 'bg-busy'}"></span>
        <div class="min-w-0">
          <div class="truncate">{a.name}</div>
          <div class="text-[10px] {a.health === 'failing' ? 'text-danger' : 'text-busy'}">
            {a.health === 'failing' ? 'failing' : 'not checked'}{a.error ? `: ${a.error}` : ''}
          </div>
        </div>
      </div>
    {/each}
  </div>
  <button class="mt-2 flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-accent hover:bg-accent-soft" onclick={open}>
    <Plug size={11} /> Open Connectors
  </button>
</div>
