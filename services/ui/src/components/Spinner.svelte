<script lang="ts">
  // the page load spinner's look (.spinner in index.html): fades in after 150 ms so fast loads do
  // not flash it, follows the theme (text-mute), only fades with reduced motion
  // class: replaces the color class (empty: inherit currentColor); label: what it says to readers
  let { size = 22, class: cls = 'text-mute', label = 'Loading' }: { size?: number; class?: string; label?: string } = $props();
</script>

<svg class="spinner {cls}" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" role="status" aria-label={label}>
  <circle cx="12" cy="12" r="9" opacity="0.25" />
  <path d="M21 12a9 9 0 0 0-9-9" />
</svg>
