<script lang="ts">
  import { store } from '../lib/store.svelte';

  // Same art as public/icon.svg, but follows the app theme (store.dark) instead of the OS theme.
  let { class: cls = '' }: { class?: string } = $props();
  const c = $derived(
    store.dark
      ? { s0: '#3d5257', s1: '#253338', bubble: '#dce7e6', spark: '#3f5f66' }
      : { s0: '#7ea2a7', s1: '#4f737a', bubble: '#f7f2e8', spark: '#5b7f86' },
  );
  const id = `logo-bg-${Math.random().toString(36).slice(2, 8)}`;
</script>

<svg viewBox="0 0 512 512" class={cls} aria-hidden="true">
  <defs>
    <linearGradient {id} x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color={c.s0} />
      <stop offset="1" stop-color={c.s1} />
    </linearGradient>
  </defs>
  <rect width="512" height="512" rx="112" fill="url(#{id})" />
  <g fill={c.bubble}>
    <rect x="136" y="132" width="240" height="196" rx="70" />
    <path d="M182 300 L160 372 Q157 384 168 378 L246 320 Z" />
  </g>
  <path fill={c.spark} d="M256 170 C261 210 274 223 314 230 C274 237 261 250 256 290 C251 250 238 237 198 230 C238 223 251 210 256 170 Z" />
  <path fill="#d0a764" d="M326 168 C328 182 333 187 347 189 C333 191 328 196 326 210 C324 196 319 191 305 189 C319 187 324 182 326 168 Z" />
</svg>
