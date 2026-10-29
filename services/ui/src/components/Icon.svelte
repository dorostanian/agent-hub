<script lang="ts" module>
  import {
    Activity, BadgeCheck, Bell, Bot, CalendarCheck, Car, CircleStop, Clock, Code, FileText, Inbox,
    ListChecks, Mail, Minimize2, OctagonX, RefreshCw, Rocket, Search, ShoppingCart, Sun, Terminal,
    Wallet, Zap,
  } from '@lucide/svelte';

  const ICONS = {
    activity: Activity, 'badge-check': BadgeCheck, bell: Bell, bot: Bot,
    'calendar-check': CalendarCheck, car: Car, 'circle-stop': CircleStop, clock: Clock, code: Code,
    'file-text': FileText, inbox: Inbox, 'list-checks': ListChecks, mail: Mail,
    'minimize-2': Minimize2, 'octagon-x': OctagonX, 'refresh-cw': RefreshCw, rocket: Rocket,
    search: Search, 'shopping-cart': ShoppingCart, sun: Sun, terminal: Terminal, wallet: Wallet,
    zap: Zap,
  };
  export const ICON_NAMES = Object.keys(ICONS);
</script>

<script lang="ts">
  let { name = '', size = 14, class: cls = '' }: { name?: string; size?: number; class?: string } =
    $props();
  const Cmp = $derived(ICONS[name as keyof typeof ICONS]);
</script>

{#if Cmp}
  <Cmp {size} class={cls} strokeWidth={1.75} />
{:else if name && [...name].length <= 2}
  <span class="leading-none {cls}" style="font-size:{size}px">{name}</span>
{:else}
  <Zap {size} class={cls} strokeWidth={1.75} />
{/if}
