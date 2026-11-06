<script lang="ts">
  // the page load spinner's look (.spinner in index.html): fades in after 150 ms so fast loads do
  // not flash it, follows the theme (text-mute), only fades with reduced motion
  let { size = 22 }: { size?: number } = $props();
</script>

<svg class="spinner text-mute" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" role="status" aria-label="Loading">
  <circle cx="12" cy="12" r="9" opacity="0.25" />
  <path d="M21 12a9 9 0 0 0-9-9" />
</svg>
