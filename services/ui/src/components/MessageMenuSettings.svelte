<script lang="ts">
  import { ArrowDown, ArrowUp } from '@lucide/svelte';
  import { ICONS, menu, saveMenuPrefs } from '../lib/menu.svelte';
  import { LABELS, normalizePrefs } from '../lib/msgmenu';
  import { toast } from '../lib/store.svelte';

  // hub-wide: every device shows the same message menu; each change saves at once
  const HINTS: Record<string, string> = { select: 'touch only', speak: 'assistant messages', forward: 'prefills, never sends', pin: 'messages in a thread', answer: 'your messages with a reply', delete: 'subagent rows' };
  const rows = $derived(normalizePrefs(menu.prefs));
  let busy = $state(false);

  async function save(next: { action: string; on: boolean }[]) {
    busy = true;
    const before = menu.prefs;
    menu.prefs = next; // show at once, roll back on failure
    try {
      await saveMenuPrefs(next);
    } catch (e) {
      menu.prefs = before;
      toast(String(e));
    }
    busy = false;
  }
  const toggle = (i: number) => save(rows.map((r, j) => (j === i ? { ...r, on: !r.on } : r)));
  function move(i: number, d: number) {
    const j = i + d;
    if (j < 0 || j >= rows.length) return;
    const next = [...rows];
    [next[i], next[j]] = [next[j], next[i]];
    save(next);
  }
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">Message menu</div>
    <div class="text-[11px] text-mute">Right-click or long-press a message. Hub-wide, on every device. Items that do not fit a message are hidden there.</div>
  </div>
  <div class="divide-y divide-line rounded-lg border border-line bg-raised">
    {#each rows as r, i (r.action)}
      {@const I = ICONS[r.action]}
      <div class="flex items-center gap-2 px-2.5 py-1.5 {r.on ? '' : 'opacity-55'}">
        <I size={13} strokeWidth={1.75} class="shrink-0 text-accent" />
        <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2 text-[12px]">
          <span class="truncate">{LABELS[r.action]}{#if HINTS[r.action]}<span class="ml-1 text-[11px] text-mute">· {HINTS[r.action]}</span>{/if}</span>
          <input
            type="checkbox"
            class="ml-auto size-3.5 shrink-0 accent-[var(--accent)]"
            checked={r.on}
            disabled={busy}
            onchange={() => toggle(i)}
            aria-label="Show {LABELS[r.action]}"
          />
        </label>
        <button class="rounded p-0.5 text-mute hover:text-ink disabled:opacity-30" disabled={busy || i === 0} onclick={() => move(i, -1)} aria-label="Move {LABELS[r.action]} up"><ArrowUp size={13} /></button>
        <button class="rounded p-0.5 text-mute hover:text-ink disabled:opacity-30" disabled={busy || i === rows.length - 1} onclick={() => move(i, 1)} aria-label="Move {LABELS[r.action]} down"><ArrowDown size={13} /></button>
      </div>
    {/each}
  </div>
</div>
