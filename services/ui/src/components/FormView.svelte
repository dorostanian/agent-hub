<script lang="ts">
  import { Check } from '@lucide/svelte';
  import { answer } from '../lib/store.svelte';
  import type { Msg } from '../lib/types';

  let { m }: { m: Msg } = $props();
  const spec = $derived(m.form!);
  const done = $derived(m.answer?.type === 'form' ? (m.answer.value as Record<string, unknown>) : null);

  function initial() {
    const v: Record<string, unknown> = {};
    for (const f of m.form?.fields ?? [])
      v[f.name] = f.default ?? (f.type === 'toggle' ? false : f.type === 'multiselect' ? [] : '');
    return v;
  }
  let values = $state(initial());
  let busy = $state(false);

  function toggleMulti(name: string, opt: string) {
    const cur = (values[name] as string[]) ?? [];
    values[name] = cur.includes(opt) ? cur.filter((o) => o !== opt) : [...cur, opt];
  }
  async function submit(e: Event) {
    e.preventDefault();
    busy = true;
    const out = { ...values };
    for (const f of spec.fields) if (f.type === 'number' && out[f.name] !== '') out[f.name] = Number(out[f.name]);
    await answer(m, 'form', out);
    busy = false;
  }
  const show = (v: unknown) => (Array.isArray(v) ? v.join(', ') : typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v ?? ''));
  const input = 'w-full rounded-lg border border-line bg-panel px-2.5 py-1.5 text-[12.5px] outline-none focus:border-accent/60';
</script>

<div class="mt-2 rounded-lg border border-line bg-panel/60 p-2.5">
  {#if spec.title}<div class="mb-2 text-[12px] font-semibold">{spec.title}</div>{/if}
  {#if done}
    <dl class="space-y-1 text-[12px]">
      {#each spec.fields as f (f.name)}
        <div class="flex gap-2"><dt class="w-1/3 shrink-0 text-mute">{f.label ?? f.name}</dt><dd class="min-w-0 break-words">{show(done[f.name])}</dd></div>
      {/each}
    </dl>
    <div class="mt-2 flex items-center gap-1 text-[11px] text-idle"><Check size={12} /> Submitted</div>
  {:else}
    <form class="space-y-2" onsubmit={submit}>
      {#each spec.fields as f (f.name)}
        <label class="block">
          <span class="mb-0.5 block text-[11px] text-mute">{f.label ?? f.name}{f.required ? ' *' : ''}</span>
          {#if f.type === 'textarea'}
            <textarea class="{input} min-h-16" bind:value={values[f.name]} required={f.required} placeholder={f.placeholder}></textarea>
          {:else if f.type === 'number'}
            <input type="number" step="any" class={input} bind:value={values[f.name]} required={f.required} placeholder={f.placeholder} />
          {:else if f.type === 'date'}
            <input type="date" class={input} bind:value={values[f.name]} required={f.required} />
          {:else if f.type === 'select'}
            <select class={input} bind:value={values[f.name]} required={f.required}>
              <option value="" disabled>Choose…</option>
              {#each f.options ?? [] as o (o)}<option value={o}>{o}</option>{/each}
            </select>
          {:else if f.type === 'multiselect'}
            <div class="flex flex-wrap gap-1">
              {#each f.options ?? [] as o (o)}
                {@const on = (values[f.name] as string[]).includes(o)}
                <button type="button" class="rounded-full border px-2.5 py-1 text-[11.5px] {on ? 'border-accent bg-accent-soft text-ink' : 'border-line text-mute'}" onclick={() => toggleMulti(f.name, o)}>{o}</button>
              {/each}
            </div>
          {:else if f.type === 'toggle'}
            <button
              type="button"
              role="switch"
              aria-checked={!!values[f.name]}
              aria-label={f.label ?? f.name}
              class="relative h-5 w-9 rounded-full transition-colors {values[f.name] ? 'bg-accent' : 'bg-line'}"
              onclick={() => (values[f.name] = !values[f.name])}
            ><span class="absolute top-0.5 size-4 rounded-full bg-raised shadow transition-all {values[f.name] ? 'left-[18px]' : 'left-0.5'}"></span></button>
          {:else}
            <input class={input} bind:value={values[f.name]} required={f.required} placeholder={f.placeholder} />
          {/if}
        </label>
      {/each}
      <button class="rounded-lg bg-accent px-3 py-1.5 text-[12px] font-medium text-panel disabled:opacity-50" disabled={busy}>
        {spec.submit ?? 'Submit'}
      </button>
    </form>
  {/if}
</div>
