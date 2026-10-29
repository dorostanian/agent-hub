<script lang="ts">
  import { KeyRound, LockKeyhole, LogOut } from '@lucide/svelte';
  import { changePin, lockNow, signOutAll } from '../lib/auth.svelte';
  import { toast } from '../lib/store.svelte';

  let current = $state('');
  let next = $state('');
  let again = $state('');
  let error = $state('');
  let busy = $state(false);
  const digits = (v: string) => /^[0-9]{4}$/.test(v);
  const ready = $derived(digits(current) && digits(next) && digits(again));
  const pinInput = { inputmode: 'numeric', pattern: '[0-9]*', maxlength: 4, autocomplete: 'off' } as const;
  const field =
    'w-full rounded-md border border-line bg-panel px-2 py-1 text-center font-mono text-[12px] tracking-[0.3em] outline-none [-webkit-text-security:disc] focus:border-accent/60';

  async function save() {
    if (next !== again) return void (error = 'The new PINs do not match.');
    if (next === current) return void (error = 'The new PIN is the same as the current one.');
    busy = true;
    const err = await changePin(current, next);
    busy = false;
    error = err ?? '';
    if (err) return;
    current = next = again = '';
    toast('PIN changed. Other devices are signed out.');
  }

  async function signOut() {
    if (!confirm('Sign out every device, this one too? Each one needs the PIN again (they stay trusted).')) return;
    try {
      await signOutAll();
    } catch (e) {
      toast(String(e));
    }
  }
</script>

<div>
  <div class="mb-2">
    <div class="text-[12.5px] font-medium">PIN lock</div>
    <div class="text-[11px] text-mute">Each device asks for the PIN after 24 h without use.</div>
  </div>
  <div class="rounded-lg border border-line bg-raised p-2.5">
    <div class="mb-1.5 flex items-center gap-1.5 text-[12px]">
      <KeyRound size={13} class="text-accent" />
      <span class="font-medium">Change PIN</span>
      <span class="truncate text-[11px] text-mute">· signs out your other devices</span>
    </div>
    <form class="grid grid-cols-[1fr_1fr_1fr_auto] items-end gap-1.5" onsubmit={(e) => (e.preventDefault(), save())}>
      <label class="text-[10.5px] text-mute">Current<input class={field} bind:value={current} {...pinInput} /></label>
      <label class="text-[10.5px] text-mute">New<input class={field} bind:value={next} {...pinInput} /></label>
      <label class="text-[10.5px] text-mute">Repeat new<input class={field} bind:value={again} {...pinInput} /></label>
      <button class="rounded-md bg-accent px-2.5 py-1 text-[12px] text-panel disabled:opacity-40" disabled={!ready || busy}>Save</button>
    </form>
    {#if error}<div class="mt-1.5 text-[11px] text-danger">{error}</div>{/if}
  </div>
  <div class="mt-2 grid grid-cols-2 gap-2">
    <button class="flex items-center justify-center gap-1.5 rounded-lg border border-line bg-raised px-2 py-1.5 text-[12px] hover:bg-line/40" onclick={lockNow}>
      <LockKeyhole size={13} class="text-accent" /> Lock now
    </button>
    <button class="flex items-center justify-center gap-1.5 rounded-lg border border-line bg-raised px-2 py-1.5 text-[12px] text-danger hover:bg-line/40" onclick={signOut}>
      <LogOut size={13} /> Sign out all devices
    </button>
  </div>
</div>
