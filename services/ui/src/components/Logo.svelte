<script lang="ts">
  // Same art as public/icon.svg.
  let { class: cls = '' }: { class?: string } = $props();
  const id = `logo-bg-${Math.random().toString(36).slice(2, 8)}`;
</script>

<svg viewBox="0 0 512 512" class={cls} aria-hidden="true">
  <defs>
    <linearGradient {id} x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#25272d" />
      <stop offset="1" stop-color="#1a1b20" />
    </linearGradient>
  </defs>
  <rect width="512" height="512" rx="112" fill="url(#{id})" />
  <g fill="none" stroke="#97afb2" stroke-width="50" stroke-linecap="round">
    <circle cx="244" cy="290" r="78" />
    <path d="M322 212 V368" />
  </g>
  <circle cx="392" cy="168" r="26" fill="#b1a9d8" />
</svg>
