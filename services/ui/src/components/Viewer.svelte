<script lang="ts">
  import { Download, ExternalLink, ImageOff, Pause, Play, X } from '@lucide/svelte';
  import { onMount } from 'svelte';
  import { gifPlayer, isGif, type GifPlayer } from '../lib/gif';
  import { FIT, clampView, pinch, toggleZoom, zoomAt, type View } from '../lib/media';

  // full-screen view of a photo, an image file or a PDF from a message
  let { url, name = '', kind, onclose }: { url: string; name?: string; kind: 'image' | 'pdf'; onclose: () => void } =
    $props();

  let view = $state<View>(FIT);
  let drop = $state(0); // swipe down at fit size closes
  let active = $state(false); // a finger or mouse is down: no transition
  let failed = $state(false); // e.g. HEIC outside Safari
  let box: HTMLDivElement | undefined = $state();
  let img: HTMLImageElement | undefined = $state();
  let cv: HTMLCanvasElement | undefined = $state();
  let closer: HTMLButtonElement | undefined = $state();
  // an SVG fills the screen on white: many have no size and a transparent background
  const svg = $derived(/\.svg$/i.test(url));
  // a GIF plays on a canvas (WebCodecs) so it can pause and resume on the same frame; without
  // WebCodecs the img plays and pausing freezes its current frame on the canvas
  const gif = $derived(kind === 'image' && isGif(url));
  let player: GifPlayer | null = null;
  let paused = $state(false);
  let onCanvas = $state(false); // the canvas shows instead of the img
  const el = $derived(onCanvas ? cv : img); // what the viewer zooms and pans

  type Pt = [number, number];
  const pts = new Map<number, Pt>();
  let from: { v: View; mid: Pt; d: number } | null = null;
  let moved = false;
  let onImg = false;
  let tapOut = false;
  let lastTap = 0;

  onMount(() => {
    closer?.focus();
    let gone = false;
    if (gif && cv)
      gifPlayer(url, cv).then((p) => {
        if (gone) p?.close();
        else if (p) [player, onCanvas] = [p, true];
      });
    return () => {
      gone = true;
      player?.close();
    };
  });

  function toggle() {
    if (player) {
      paused = !paused;
      return paused ? player.pause() : player.play();
    }
    if (!paused) {
      if (!img?.naturalWidth || !cv) return;
      [cv.width, cv.height] = [img.naturalWidth, img.naturalHeight];
      cv.getContext('2d')?.drawImage(img, 0, 0);
    }
    paused = onCanvas = !paused;
  }

  /** A pointer relative to the box center. */
  function rel(e: { clientX: number; clientY: number }): Pt {
    const r = box!.getBoundingClientRect();
    return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2];
  }
  function bound(v: View): View {
    if (!el || !box) return v;
    return clampView(v, el.offsetWidth, el.offsetHeight, box.clientWidth, box.clientHeight);
  }
  function anchor() {
    const [a, b] = [...pts.values()];
    if (!a) from = null;
    else if (!b) from = { v: view, mid: a, d: 0 };
    else from = { v: view, mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], d: Math.hypot(a[0] - b[0], a[1] - b[1]) };
  }

  function down(e: PointerEvent) {
    if (e.button !== 0) return;
    box!.setPointerCapture(e.pointerId);
    if (!pts.size) {
      moved = false;
      tapOut = false;
      onImg = e.target === el;
    }
    pts.set(e.pointerId, rel(e));
    active = true;
    anchor();
  }
  function move(e: PointerEvent) {
    if (!pts.has(e.pointerId) || !from) return;
    pts.set(e.pointerId, rel(e));
    const [a, b] = [...pts.values()];
    if (b) {
      moved = true;
      view = bound(pinch(from.v, from.mid, from.d, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], Math.hypot(a[0] - b[0], a[1] - b[1])));
      return;
    }
    const dx = a[0] - from.mid[0];
    const dy = a[1] - from.mid[1];
    if (Math.hypot(dx, dy) > 6) moved = true;
    if (from.v.scale > 1) view = bound({ scale: from.v.scale, x: from.v.x + dx, y: from.v.y + dy });
    else if (e.pointerType === 'touch') drop = Math.max(0, dy);
  }
  function up(e: PointerEvent) {
    if (!pts.delete(e.pointerId)) return;
    if (pts.size) return anchor(); // one finger left: it pans on from here
    from = null;
    active = false;
    if (drop > 90) return onclose();
    drop = 0;
    if (moved || e.type === 'pointercancel') return;
    // a tap on the dark around the image closes on its click (closing now would let that click
    // land on the chat below); a double tap on the image zooms
    if (!onImg) return void (tapOut = true);
    const now = Date.now();
    if (now - lastTap < 300) {
      lastTap = 0;
      view = bound(toggleZoom(view, ...rel(e)));
    } else lastTap = now;
  }
  function wheel(e: WheelEvent) {
    e.preventDefault();
    // trackpad pinch arrives as ctrl + wheel with small deltas
    view = bound(zoomAt(view, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.002)), ...rel(e)));
  }
  function onKey(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();
    onclose();
  }
  const btn = 'flex size-8 items-center justify-center rounded-full bg-white/10 text-white/85 transition-colors hover:bg-white/20';
</script>

<svelte:window onkeydown={onKey} />

<div
  class="fixed inset-0 z-[70] flex flex-col"
  style="background-color: rgb(0 0 0 / {0.96 - Math.min(drop / 400, 0.5)})"
  role="dialog"
  aria-modal="true"
  tabindex="-1"
  aria-label={name || (kind === 'pdf' ? 'PDF' : 'Photo')}
  data-viewer={kind}
  ontouchstart={(e) => e.stopPropagation()}
>
  <div class="safe-top flex shrink-0 items-center gap-1.5 px-3 pb-2 text-[12px] text-white/85">
    <div class="flex h-8 min-w-0 flex-1 items-center"><span class="truncate" title={name}>{name}</span></div>
    {#if gif}
      <button class={btn} title={paused ? 'Play' : 'Pause'} aria-label={paused ? 'Play' : 'Pause'} onclick={toggle}>
        {#if paused}<Play size={15} />{:else}<Pause size={15} />{/if}
      </button>
    {/if}
    <a href={url} target="_blank" rel="noopener" class={btn} title="Open in a new tab" aria-label="Open in a new tab"><ExternalLink size={15} /></a>
    <a href={url} download={name || ''} class={btn} title="Download" aria-label="Download"><Download size={15} /></a>
    <button bind:this={closer} class={btn} title="Close (Esc)" aria-label="Close" onclick={onclose}><X size={16} /></button>
  </div>

  <div class="relative min-h-0 flex-1">
    {#if kind === 'pdf'}
      <iframe src={url} title={name || 'PDF'} class="h-full w-full border-0 bg-white"></iframe>
      <!-- phones may show only the first page in a frame (iOS) or none (Android): the full PDF opens in the browser -->
      <a
        href={url}
        target="_blank"
        rel="noopener"
        class="absolute bottom-[max(env(safe-area-inset-bottom),1rem)] left-1/2 hidden -translate-x-1/2 items-center gap-1.5 rounded-full bg-black/70 px-3.5 py-1.5 text-[12px] text-white shadow pointer-coarse:flex"
      ><ExternalLink size={13} /> Open full PDF</a>
    {:else if failed}
      <div class="flex h-full flex-col items-center justify-center gap-3 text-[12.5px] text-white/75">
        <ImageOff size={28} strokeWidth={1.5} />
        <span>This browser cannot show this image.</span>
        <a href={url} download={name || ''} class="flex items-center gap-1.5 rounded-full bg-white/15 px-3.5 py-1.5 text-white"><Download size={13} /> Download</a>
      </div>
    {:else}
      {@const place = `transform: translate(${view.x}px, ${view.y + drop}px) scale(${view.scale}); cursor: ${view.scale > 1 ? 'grab' : 'zoom-in'}`}
      <div
        bind:this={box}
        class="absolute inset-0 flex touch-none items-center justify-center overflow-hidden p-2 select-none"
        role="presentation"
        onpointerdown={down}
        onpointermove={move}
        onpointerup={up}
        onpointercancel={up}
        onclick={() => tapOut && onclose()}
        onwheel={wheel}
      >
        <img
          bind:this={img}
          src={url}
          alt={name}
          draggable="false"
          onerror={() => (failed = true)}
          class="rounded-md object-contain {svg ? 'h-full w-full bg-white' : 'max-h-full max-w-full'} {active ? '' : 'transition-transform duration-150'} {onCanvas ? 'hidden' : ''}"
          style={place}
        />
        {#if gif}
          <canvas
            bind:this={cv}
            aria-label={name}
            class="max-h-full max-w-full rounded-md object-contain {active ? '' : 'transition-transform duration-150'} {onCanvas ? '' : 'hidden'}"
            style={place}
          ></canvas>
        {/if}
      </div>
    {/if}
  </div>
</div>
