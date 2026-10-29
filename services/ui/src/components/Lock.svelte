<script lang="ts">
  import { LockKeyhole, ShieldCheck, WifiOff } from '@lucide/svelte';
  import { onMount } from 'svelte';
  import { auth, checkAuth, setupPin, unlock } from '../lib/auth.svelte';
  import { store } from '../lib/store.svelte';
  import Logo from './Logo.svelte';

  // Lock screen and first-open setup. One hidden input over the four boxes: tapping them opens
  // the numeric keypad on phones, and the PIN is sent as soon as it has 4 digits.
  let pin = $state('');
  let first = $state<string | null>(null); // setup: the PIN typed once, waiting for the repeat
  let error = $state('');
  let busy = $state(false);
  let shake = $state(false);
  let focused = $state(false);
  let input = $state<HTMLInputElement>();

  const setup = $derived(auth.state === 'setup');
  const wait = $derived(Math.max(0, Math.round((auth.blockedUntil - store.now) / 1000)));
  const clock = $derived(`${Math.floor(wait / 60)}:${String(wait % 60).padStart(2, '0')}`);
  const title = $derived(setup ? (first ? 'Repeat your PIN' : 'Set a PIN') : 'Agent Hub is locked');
  const hint = $derived(
    setup
      ? first
        ? 'Type the same 4 digits again.'
        : 'Choose 4 digits. You need them on each device after a day without use.'
      : 'Enter your PIN to continue.',
  );

  onMount(() => {
    input?.focus();
    // hub not reachable yet: keep asking
    const t = setInterval(() => auth.state === 'offline' && checkAuth(), 3000);
    return () => clearInterval(t);
  });

  // a block that just ended: ready for the next try
  $effect(() => {
    if (wait === 0) input?.focus();
  });

  function fail(msg: string) {
    error = msg;
    pin = '';
    shake = true;
    setTimeout(() => (shake = false), 400);
  }

  async function submit() {
    if (pin.length !== 4 || busy || wait) return;
    if (setup && !first) {
      first = pin;
      pin = '';
      error = '';
      return;
    }
    if (setup && first !== pin) {
      first = null;
      return fail('The PINs did not match. Start again.');
    }
    busy = true;
    const err = setup ? await setupPin(pin) : await unlock(pin);
    busy = false;
    if (err) fail(err);
  }

  function oninput() {
    pin = pin.replace(/\D/g, '').slice(0, 4);
    if (pin) error = '';
    if (pin.length === 4) submit();
  }
</script>

<div class="safe-top flex h-dvh flex-col items-center justify-center bg-bg px-6">
  {#if auth.state === 'checking'}
    <Logo class="size-11 opacity-60" />
  {:else if auth.state === 'offline'}
    <div class="flex max-w-xs flex-col items-center gap-2 text-center">
      <WifiOff size={20} class="text-mute" />
      <p class="text-[12.5px] text-mute">Cannot reach the hub. Trying again…</p>
    </div>
  {:else}
    <div class="flex w-full max-w-[280px] flex-col items-center text-center">
      <div class="relative mb-4">
        <Logo class="size-12" />
        <span class="absolute -right-1.5 -bottom-1.5 flex size-6 items-center justify-center rounded-full border border-line bg-raised text-accent shadow-sm">
          {#if setup}<ShieldCheck size={13} />{:else}<LockKeyhole size={13} />{/if}
        </span>
      </div>
      <h1 class="text-[15px] font-semibold">{title}</h1>
      <p class="mt-1 text-[12px] leading-relaxed text-mute">{hint}</p>

      <div class="relative mt-5 {shake ? 'shake' : ''}">
        <div class="flex gap-2.5" aria-hidden="true">
          {#each [0, 1, 2, 3] as i (i)}
            <div
              class="flex h-12 w-10 items-center justify-center rounded-xl border bg-raised transition-colors
                {focused && i === Math.min(pin.length, 3) && !wait ? 'border-accent/70' : 'border-line'}
                {wait ? 'opacity-50' : ''}"
            >
              {#if i < pin.length}<span class="size-2.5 rounded-full bg-ink"></span>{/if}
            </div>
          {/each}
        </div>
        <input
          bind:this={input}
          bind:value={pin}
          {oninput}
          onfocus={() => (focused = true)}
          onblur={() => (focused = false)}
          class="absolute inset-0 h-full w-full cursor-pointer text-[16px] caret-transparent opacity-0"
          type="text"
          inputmode="numeric"
          pattern="[0-9]*"
          maxlength="4"
          autocomplete="off"
          autocapitalize="off"
          spellcheck="false"
          enterkeyhint="go"
          readonly={busy}
          disabled={wait > 0}
          aria-label={title}
        />
      </div>

      <div class="mt-4 min-h-9 text-[11.5px] leading-relaxed">
        {#if wait}
          <div class="text-busy">Too many wrong tries. Try again in <span class="font-mono tabular-nums">{clock}</span>.</div>
        {:else if error}
          <div class="text-danger">{error}</div>
        {:else if busy}
          <div class="text-mute">Checking…</div>
        {:else if !focused}
          <button class="text-accent" onclick={() => input?.focus()}>Tap to type your PIN</button>
        {/if}
      </div>

      {#if setup && first}
        <button class="text-[11.5px] text-mute hover:text-ink" onclick={() => ((first = null), (pin = ''), input?.focus())}>Start over</button>
      {:else if !setup}
        <p class="text-[10.5px] text-mute/80">Forgot it? Run <code class="font-mono">task pin:reset</code> on the hub machine.</p>
      {/if}
    </div>
  {/if}
</div>

<style>
  .shake {
    animation: shake 0.35s ease-in-out;
  }
  @keyframes shake {
    20%,
    60% {
      transform: translateX(-6px);
    }
    40%,
    80% {
      transform: translateX(6px);
    }
  }
</style>
