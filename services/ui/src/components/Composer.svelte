<script lang="ts">
  import { ArrowUp, ImagePlus, Mic, Square, X, Zap } from '@lucide/svelte';
  import { currentHost, isTouch, runCommand, send, sendPhotos, sendVoice, store, toast } from '../lib/store.svelte';
  import type { Command } from '../lib/types';
  import { longpress, plain } from '../lib/util';
  import Icon from './Icon.svelte';

  const host = $derived(currentHost());
  const cmds = $derived(host?.commands ?? []);
  const pinned = $derived(cmds.filter((c) => c.pinned));
  let text = $state('');
  let ta: HTMLTextAreaElement | undefined = $state();
  let hi = $state(0);

  const query = $derived(text.startsWith('/') && !/\s/.test(text) ? text.slice(1).toLowerCase() : null);
  const slash = $derived(
    query === null
      ? []
      : cmds.filter((c) => c.name.includes(query) || c.description.toLowerCase().includes(query)),
  );

  $effect(() => {
    void text;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = `${Math.min(ta.scrollHeight, 200)}px`;
  });
  $effect(() => {
    void query;
    hi = 0;
  });

  function choose(c: Command) {
    if (c.args) {
      text = `/${c.name} `;
      ta?.focus();
      return;
    }
    text = '';
    runCommand(c);
  }

  // photos: paste, drag-drop, or the attach button (camera or library on mobile)
  const MAX_BYTES = 15 * 1024 * 1024;
  let photos = $state<{ file: File; url: string }[]>([]);
  let picker: HTMLInputElement | undefined = $state();
  let dragging = $state(false);

  function addPhotos(files: Iterable<File>) {
    for (const f of files) {
      if (!f.type.startsWith('image/')) continue;
      if (f.size > MAX_BYTES) {
        toast(`${f.name || 'Photo'} is larger than 15 MB`);
        continue;
      }
      if (photos.length >= 10) {
        toast('At most 10 photos per message');
        break;
      }
      photos.push({ file: f, url: URL.createObjectURL(f) });
    }
  }
  function removePhoto(i: number) {
    URL.revokeObjectURL(photos[i].url);
    photos.splice(i, 1);
  }
  function onPaste(e: ClipboardEvent) {
    const files = [...(e.clipboardData?.files ?? [])].filter((f) => f.type.startsWith('image/'));
    if (!files.length) return;
    e.preventDefault();
    addPhotos(files);
  }
  function onDrop(e: DragEvent) {
    dragging = false;
    if (!e.dataTransfer?.files.length) return;
    e.preventDefault();
    addPhotos(e.dataTransfer.files);
  }
  function onDragOver(e: DragEvent) {
    if (!e.dataTransfer?.types.includes('Files')) return;
    e.preventDefault();
    dragging = true;
  }
  function onPick(e: Event) {
    const input = e.target as HTMLInputElement;
    addPhotos(input.files ?? []);
    input.value = '';
  }

  function submit() {
    const t = text.trim();
    if (photos.length) {
      sendPhotos(photos.map((p) => p.file), t);
      photos = [];
      text = '';
      return;
    }
    if (!t) return;
    if (t.startsWith('/')) {
      const name = t.slice(1).split(/\s+/)[0];
      const c = cmds.find((x) => x.name === name);
      if (c) {
        text = '';
        runCommand(c, t.slice(1 + name.length).trim());
        return;
      }
    }
    send(t);
    text = '';
  }

  function onKey(e: KeyboardEvent) {
    if (slash.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        hi = (hi + (e.key === 'ArrowDown' ? 1 : slash.length - 1)) % slash.length;
        return;
      }
      if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) {
        e.preventDefault();
        choose(slash[hi]);
        return;
      }
    }
    if (e.key === 'Escape') {
      if (text) text = '';
      else store.replyTo = null;
      return;
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !isTouch()) {
      e.preventDefault();
      submit();
    }
  }

  // voice: click to toggle on desktop; on touch hold to record, or tap to start and tap again to send
  let rec: MediaRecorder | null = null;
  let recording = $state(false);
  let started = $state(0);
  let holding = false;
  let tapMode = false;
  let downAt = 0;
  let cancelled = false;

  async function startRec() {
    if (recording) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      toast('Voice needs HTTPS and a browser with MediaRecorder');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      // iOS/macOS Safari: audio/mp4; others: webm/opus
      const safari = /^((?!chrome|chromium|crios|android).)*safari/i.test(navigator.userAgent);
      const order = safari
        ? ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm']
        : ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
      const mime = order.find((t) => MediaRecorder.isTypeSupported?.(t));
      const r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      r.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks, { type: r.mimeType || 'audio/webm' });
        if (!cancelled && Date.now() - started > 700 && blob.size) sendVoice(blob);
      };
      rec = r;
      cancelled = false;
      started = Date.now();
      r.start();
      recording = true;
      if (isTouch() && !holding && !tapMode) stopRec();
    } catch (e) {
      toast(`Microphone unavailable: ${e}`);
    }
  }
  function stopRec(cancel = false) {
    if (!rec || !recording) return;
    cancelled = cancel;
    rec.stop();
    recording = false;
  }
  function micDown(e: PointerEvent) {
    if (e.pointerType !== 'touch') return;
    e.preventDefault();
    if (recording) {
      tapMode = false;
      stopRec();
      return;
    }
    holding = true;
    tapMode = false;
    downAt = Date.now();
    startRec();
  }
  function micUp(e: PointerEvent) {
    if (e.pointerType !== 'touch' || !holding) return;
    holding = false;
    if (Date.now() - downAt < 400) tapMode = true;
    else stopRec();
  }
  function micClick(e: MouseEvent) {
    if (isTouch() || (e as PointerEvent).pointerType === 'touch') return;
    if (recording) stopRec();
    else startRec();
  }
  const recTime = $derived(recording ? Math.max(0, Math.floor((store.now - started) / 1000)) : 0);
</script>

<svelte:window onpaste={onPaste} />

<div
  class="safe-bottom relative border-t border-line bg-panel/90 px-3 pt-2 backdrop-blur md:px-6"
  role="region"
  aria-label="Composer"
  ondragover={onDragOver}
  ondragleave={() => (dragging = false)}
  ondrop={onDrop}
>
  {#if dragging}
    <div class="pointer-events-none absolute inset-1 z-10 flex items-center justify-center rounded-xl border-2 border-dashed border-accent/60 bg-accent-soft/80 text-[12px] text-accent">
      Drop photos to attach
    </div>
  {/if}
  <div class="relative mx-auto max-w-3xl">
    {#if slash.length}
      <div class="absolute right-0 bottom-full left-0 mb-2 max-h-72 overflow-y-auto rounded-xl border border-line bg-raised p-1 shadow-lg">
        {#each slash as c, i (c.name)}
          <button
            class="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left {i === hi ? 'bg-accent-soft' : 'hover:bg-line/40'}"
            onmouseenter={() => (hi = i)}
            onclick={() => choose(c)}
          >
            <Icon name={c.icon} class="text-accent" />
            <span class="font-mono text-[12px]">/{c.name}</span>
            <span class="truncate text-[11.5px] text-mute">{c.description}</span>
            {#if c.args}<span class="ml-auto shrink-0 text-[10.5px] text-mute/70 italic">{c.args}</span>{/if}
          </button>
        {/each}
      </div>
    {/if}

    {#if pinned.length}
      <div class="no-scrollbar mb-2 flex gap-1.5 overflow-x-auto">
        {#each pinned as c (c.name)}
          <button
            class="flex shrink-0 items-center gap-1.5 rounded-full border border-line bg-raised px-2.5 py-1 text-[11.5px] text-mute hover:border-accent/50 hover:text-ink
              {c.action === 'interrupt' ? 'hover:text-danger' : ''}"
            title={c.description}
            onclick={() => choose(c)}
          >
            <Icon name={c.icon} size={12} />
            {c.name}
          </button>
        {/each}
      </div>
    {/if}

    {#if store.replyTo}
      <div class="mb-1.5 flex items-center gap-2 rounded-lg border-l-2 border-accent bg-accent-soft/60 px-2.5 py-1 text-[11.5px]">
        <span class="text-accent">Reply</span>
        <span class="min-w-0 flex-1 truncate text-mute">{plain(store.replyTo.html) || store.replyTo.text || 'voice note'}</span>
        <button class="text-mute hover:text-ink" onclick={() => (store.replyTo = null)} aria-label="Cancel reply"><X size={13} /></button>
      </div>
    {/if}

    {#if photos.length}
      <div class="no-scrollbar mb-2 flex gap-1.5 overflow-x-auto pt-1">
        {#each photos as p, i (p.url)}
          <div class="relative shrink-0">
            <img src={p.url} alt="" class="size-16 rounded-lg border border-line object-cover" />
            <button
              class="absolute -top-1 -right-1 rounded-full border border-line bg-raised p-0.5 text-mute shadow-sm hover:text-danger"
              onclick={() => removePhoto(i)}
              aria-label="Remove photo"
            ><X size={12} /></button>
          </div>
        {/each}
      </div>
    {/if}

    <div class="flex items-end gap-1">
      <button
        class="mb-0.5 rounded-full p-2 text-mute hover:bg-line/50 hover:text-accent"
        title="Commands"
        onclick={() => (store.palette = 'commands')}
      ><Zap size={17} /></button>
      <button
        class="mb-0.5 rounded-full p-2 text-mute hover:bg-line/50 hover:text-accent disabled:opacity-40"
        title="Attach photos (or paste / drop)"
        aria-label="Attach photos"
        disabled={!host}
        onclick={() => picker?.click()}
      ><ImagePlus size={17} /></button>
      <input bind:this={picker} type="file" accept="image/*" multiple class="hidden" onchange={onPick} />
      <div class="flex min-h-10 flex-1 items-center rounded-2xl border border-line bg-raised px-3.5 focus-within:border-accent/50">
        {#if recording}
          <div class="flex flex-1 items-center gap-2 py-2.5 text-[13px] text-danger">
            <span class="size-2 animate-pulse rounded-full bg-danger"></span>
            Recording {Math.floor(recTime / 60)}:{String(recTime % 60).padStart(2, '0')}
            <button
              class="ml-auto flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-[11px] text-mute hover:text-ink"
              onclick={() => ((tapMode = false), stopRec(true))}
            ><X size={12} /> Cancel</button>
          </div>
        {:else}
          <textarea
            id="composer-input"
            bind:this={ta}
            bind:value={text}
            onkeydown={onKey}
            rows="1"
            placeholder={!host ? 'Pick an assistant' : photos.length ? 'Add a caption…' : `Message ${host.name}…`}
            disabled={!host}
            class="max-h-[200px] flex-1 resize-none bg-transparent py-2.5 text-[16px] leading-snug outline-none placeholder:text-mute/70 md:text-[13px]"
          ></textarea>
        {/if}
      </div>
      {#if text.trim() || photos.length}
        <button
          class="mb-0.5 rounded-full bg-accent p-2.5 text-panel shadow-sm transition-transform active:scale-95"
          onclick={submit}
          use:longpress={() => (store.palette = 'commands')}
          aria-label="Send"
        ><ArrowUp size={17} /></button>
      {:else}
        <button
          class="mb-0.5 touch-none rounded-full p-2.5 shadow-sm transition-all select-none
            {recording ? 'scale-110 bg-danger text-panel' : 'bg-accent text-panel'}"
          onpointerdown={micDown}
          onpointerup={micUp}
          onpointercancel={() => stopRec(true)}
          onclick={micClick}
          oncontextmenu={(e) => e.preventDefault()}
          disabled={!host}
          title={recording ? 'Stop and send' : isTouch() ? 'Hold to record, or tap to start' : 'Record voice'}
          aria-label="Voice"
        >{#if recording}<Square size={17} />{:else}<Mic size={17} />{/if}</button>
      {/if}
    </div>
  </div>
</div>
