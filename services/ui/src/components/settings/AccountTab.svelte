<script lang="ts">
  import { CircleCheck } from '@lucide/svelte';
  import { ago, pctTone, type HostSettings } from '../../lib/hostinfo';
  import { store } from '../../lib/store.svelte';
  import InfoHead from './InfoHead.svelte';
  import Kv from './Kv.svelte';
  import Notice from './Notice.svelte';

  let { s }: { s: HostSettings } = $props();
  const a = $derived(s.info.account);
  const u = $derived(s.info.usage);
  const o = $derived(a?.oauth ?? {});
  const tier = $derived([o.userRateLimitTier, o.organizationRateLimitTier].filter(Boolean).join(' · '));
</script>

<InfoHead name={s.host} title="Account" parts={['account', 'usage']} at={a?.at} hint="claude auth status" />
{#if !a}
  <Notice>No account data yet. Tap Refresh.</Notice>
{:else}
  {#if a.needs_login}
    <div class="mb-2"><Notice tone="danger">Needs login: the session asks to run /login. Re-login from the app comes in a later version.</Notice></div>
  {:else if a.loggedIn}
    <div class="mb-2 flex items-center gap-1.5 text-[12px] text-idle"><CircleCheck size={14} /> Logged in <span class="text-mute">via {a.authMethod ?? '?'}</span></div>
  {/if}
  {#if a.error}<div class="mb-2"><Notice tone="busy">{a.error}</Notice></div>{/if}
  <div class="rounded-lg border border-line bg-raised px-2.5 py-1">
    <Kv label="Name" value={o.displayName} />
    <Kv label="Email" value={a.email} />
    <Kv label="Organization" value={a.orgName ?? o.organizationName} />
    <Kv label="Plan" value={a.subscriptionType} />
    <Kv label="Billing" value={o.billingType} />
    <Kv label="Seat" value={o.seatTier} />
    <Kv label="Rate limit" value={tier} mono />
    <Kv label="Extra usage" value={o.hasExtraUsageEnabled === undefined ? null : o.hasExtraUsageEnabled ? 'on' : 'off'} />
    <Kv label="Provider" value={a.apiProvider} />
  </div>
{/if}

<div class="mt-4">
  <div class="mb-1.5 flex items-baseline gap-2">
    <span class="text-[12.5px] font-medium">Usage</span>
    <span class="text-[11px] text-mute">{u?.measured_at ? `measured ${ago(u.measured_at, store.now)}` : 'not measured yet'} · at most every 15 min</span>
  </div>
  {#if u?.error}
    <Notice tone="busy">{u.error}</Notice>
  {:else if u?.limits?.length}
    {#if u.plan}<div class="mb-1.5 text-[11px] text-mute">{u.plan}</div>{/if}
    <div class="space-y-2 rounded-lg border border-line bg-raised p-2.5">
      {#each u.limits as l (l.label)}
        <div>
          <div class="flex items-baseline gap-2 text-[11.5px]">
            <span class="min-w-0 flex-1 truncate">{l.label}</span>
            <span class="font-medium tabular-nums">{l.pct}%</span>
          </div>
          <div class="mt-1 h-1.5 overflow-hidden rounded-full bg-line/60">
            <div class="h-full rounded-full {pctTone(l.pct)}" style="width:{Math.max(2, l.pct)}%"></div>
          </div>
          {#if l.resets}<div class="mt-0.5 text-[10.5px] text-mute">resets {l.resets}</div>{/if}
        </div>
      {/each}
    </div>
  {:else}
    <Notice>Tap Refresh to measure (runs /usage on the host).</Notice>
  {/if}
</div>

