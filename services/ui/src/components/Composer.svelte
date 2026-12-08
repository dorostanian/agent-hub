<script lang="ts">
  import { tick } from 'svelte';
  import { ArrowUp, Bot, Cpu, FileText, ImagePlus, Mic, Paperclip, Square, X, Zap } from '@lucide/svelte';
  import { clearFilter, currentHost, filterOf, isTouch, runCommand, send, sendFiles, sendPhotos, sendVoice, store, threadTitle, toast, viewOf } from '../lib/store.svelte';
  import { agentId, endedAgentId, selectedAgent } from '../lib/rowfilter';
  import { workerHue } from '../lib/worker';
  import type { Command } from '../lib/types';
  import { buttons, cancel, initial, key, pickMime, press, started, verdict, type Action, type Rec } from '../lib/recorder';
  import { resumeAudio, suspendAudio } from '../lib/sound';
  import { fileSize, longpress, plain } from '../lib/util';
  import { menu } from '../lib/menu.svelte';
  import { loadDraft, saveDraft } from '../lib/drafts';
  import { attachments } from '../lib/attachments';
  import { recallKey, sentTexts } from '../lib/recall';
  import { completeShortcode, emojiQuery, insertEmoji, searchEmoji, type Emoji } from '../lib/emoji';
  import Icon from './Icon.svelte';
  import EffortIcon from './EffortIcon.svelte';

  const host = $derived(currentHost());
  // a thread tab: the placeholder names the thread the message goes to
  const thread = $derived.by(() => {
    const v = host ? viewOf(host.name) : 'all';
    return host && typeof v === 'number' ? threadTitle(host.name, v) : undefined;
  });
  // one agent selected in the thread filter: typed messages go to it (attachments and voice do not)
  const toName = $derived(host ? selectedAgent(filterOf(host.name, viewOf(host.name))) : null);
  const toId = $derived(toName ? agentId(toName, host?.agents?.active) : null);
  // an ended agent: the message reopens it (same agent, same context)
  const reopenId = $derived(toName && !toId ? endedAgentId(toName, host?.agents?.finished) : null);
  const cmds = $derived(host?.commands ?? []);
  const pinned = $derived(cmds.filter((c) => c.pinned));
  let text = $state('');
  // model and effort for this message's subagents ('' = default); reset after each send
  const MODELS = ['', 'haiku', 'sonnet', 'opus', 'fable'];
  const LEVELS = ['', 'low', 'medium', 'high', 'xhigh'];
  let pick = $state({ model: '', effort: '' });
  let runOpen = $state(false);
  let ta: HTMLTextAreaElement | undefined = $state();
  // one draft per assistant: switching restores that assistant's text and attachments, every edit is saved for the current one
  let draftHost: string | null = null;
  $effect(() => {
    const h = host?.name ?? null;
    const t = text;
    const files = { photos: photos.map((p) => p.file), docs: [...docs] };
    if (h !== draftHost) {
      draftHost = h;
      text = h ? loadDraft(h) : '';
      restore(h);
      return;
    }
    if (h) {
      saveDraft(h, t);
      attachments.save(h, files);
    }
  });
  function restore(h: string | null) {
    const a = h ? attachments.load(h) : { photos: [], docs: [] };
    for (const p of photos) URL.revokeObjectURL(p.url);
    photos = a.photos.map((file) => ({ file, url: URL.createObjectURL(file) }));
    docs = a.docs;
  }
  // after a reload the files arrive from storage a moment later
  attachments.hydrate().then(() => {
    if (draftHost && !photos.length && !docs.length) restore(draftHost);
  });
  let hi = $state(0);
  // ArrowUp brings back the messages sent in this tab to edit and send again (lib/recall.ts)
  const sent = $derived(host ? sentTexts(store.messages[host.name] ?? []) : []);
  let recall = -1;

  const query = $derived(text.startsWith('/') && !/\s/.test(text) ? text.slice(1).toLowerCase() : null);
  const slash = $derived(
    query === null
      ? []
      : cmds.filter((c) => c.name.includes(query) || c.description.toLowerCase().includes(query)),
  );

  // `:sm` at the caret suggests emoji (lib/emoji.ts); Esc shuts the list until the next colon
  let caret = $state(0);
  let emoShut = $state(-1);
  const emo = $derived(slash.length ? null : emojiQuery(text, caret));
  const emoList = $derived(emo && emo.start !== emoShut ? searchEmoji(emo.q) : []);
  function syncCaret() {
    if (ta) caret = ta.selectionStart;
  }
  function onInput() {
    if (!ta) return;
    const done = completeShortcode(ta.value, ta.selectionStart);
    if (!done) return syncCaret();
    text = done.text;
    caret = done.caret;
    tick().then(() => ta?.setSelectionRange(done.caret, done.caret));
  }
  function pickEmoji(e: Emoji) {
    if (!emo) return;
    const r = insertEmoji(text, emo.start, caret, e.emoji);
    text = r.text;
    caret = r.caret;
    ta?.focus();
    tick().then(() => ta?.setSelectionRange(r.caret, r.caret));
  }

  function fit() {
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = `${Math.min(ta.scrollHeight, 200)}px`;
  }
  $effect(() => {
    void text;
    fit();
  });
  $effect(() => {
    void query;
    void emo?.q;
    hi = 0;
  });
  // "Forward to": prefill from the message menu, cursor at the end, never sent on its own
  $effect(() => {
    const d = menu.draft;
    if (d === null) return;
    menu.draft = null;
    text = d;
    tick().then(() => {
      fit();
      ta?.focus();
      ta?.setSelectionRange(d.length, d.length);
    });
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
  // files of any type: the paperclip, or a paste or drop that is not an image
  const MAX_FILE_BYTES = 25 * 1024 * 1024;
  let docs = $state<File[]>([]);
  let docPicker: HTMLInputElement | undefined = $state();

  function addFiles(files: Iterable<File>) {
    for (const f of files) {
      if (f.size > MAX_FILE_BYTES) {
        toast(`${f.name || 'File'} is larger than 25 MB`);
        continue;
      }
      if (docs.length >= 10) {
        toast('At most 10 files per message');
        break;
      }
      docs.push(f);
    }
  }
  function addAny(files: Iterable<File>) {
    const all = [...files];
    addPhotos(all.filter((f) => f.type.startsWith('image/')));
    addFiles(all.filter((f) => !f.type.startsWith('image/')));
  }
  function onPaste(e: ClipboardEvent) {
    const files = [...(e.clipboardData?.files ?? [])];
    if (!files.length) return;
    e.preventDefault();
    addAny(files);
  }
  function onDrop(e: DragEvent) {
    dragging = false;
    if (!e.dataTransfer?.files.length) return;
    e.preventDefault();
    addAny(e.dataTransfer.files);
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
  function onPickFiles(e: Event) {
    const input = e.target as HTMLInputElement;
    addFiles(input.files ?? []);
    input.value = '';
  }

  /** Photos and files go as two messages; the caption goes with the photos. Resolves to the id of
   * the first one (a voice note recorded with them replies to it). */
  function sendAttachments(): Promise<number | null> {
    const t = text.trim();
    const run = { ...pick };
    const p = photos.length ? sendPhotos(photos.map((x) => x.file), t, run) : null;
    const d = docs.length ? sendFiles(docs, photos.length ? '' : t, run) : null;
    photos = [];
    docs = [];
    text = '';
    resetPick();
    return p ?? d ?? Promise.resolve(null);
  }

  function submit() {
    const t = text.trim();
    if (photos.length || docs.length) {
      sendAttachments();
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
    send(t, { ...pick }, toName ? { worker: toName, agent_id: toId ?? reopenId } : undefined);
    text = '';
    resetPick();
  }

  function resetPick() {
    pick = { model: '', effort: '' };
    runOpen = false;
  }

  function onKey(e: KeyboardEvent) {
    if (rs.phase !== 'idle') return; // Enter and Esc belong to the recorder (onWinKey)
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
    if (emoList.length && emo && !e.isComposing) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        hi = (hi + (e.key === 'ArrowDown' ? 1 : emoList.length - 1)) % emoList.length;
        return;
      }
      if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) {
        e.preventDefault();
        pickEmoji(emoList[hi]);
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        emoShut = emo.start;
        return;
      }
    }
    const next = ta && recallKey(e, { at: recall, texts: sent, text, start: ta.selectionStart, end: ta.selectionEnd });
    if (typeof next === 'number') {
      e.preventDefault();
      recall = next;
      const t = next < 0 ? '' : sent[next];
      text = t;
      tick().then(() => ta?.setSelectionRange(t.length, t.length));
      return;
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

  // voice: one state machine (lib/recorder.ts); this block only runs its side effects
  let rs = $state<Rec>({ ...initial });
  const recording = $derived(rs.phase === 'recording');
  const starting = $derived(rs.phase === 'starting');
  let stream: MediaStream | null = null;
  let rec: MediaRecorder | null = null;
  let discard = false;

  function releaseMic() {
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
    rec = null;
    resumeAudio();
  }
  function run([next, action]: [Rec, Action]) {
    rs = next;
    if (action === 'start') begin();
    else if (action === 'stop' || action === 'cancel') finish(action === 'cancel');
  }
  async function begin() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      rs = { ...initial };
      toast('Voice needs HTTPS and a browser with MediaRecorder');
      return;
    }
    let gum: Promise<MediaStream> | null = null;
    try {
      await suspendAudio(); // iOS: a running AudioContext can hold the audio session and mute the mic
      // getUserMedia can hang (iOS permission sheet dismissed, mic busy): give up after 10 s
      gum = navigator.mediaDevices.getUserMedia({ audio: true });
      const s = await Promise.race([
        gum,
        new Promise<never>((_, reject) => setTimeout(() => reject(new Error('the microphone did not start')), 10_000)),
      ]);
      if (rs.phase !== 'starting') {
        // cancelled while the permission prompt or mic start was pending
        s.getTracks().forEach((t) => t.stop());
        resumeAudio();
        return;
      }
      stream = s;
      const mime = pickMime(navigator.userAgent, (t) => MediaRecorder.isTypeSupported?.(t) ?? false);
      const r = new MediaRecorder(s, mime ? { mimeType: mime } : undefined);
      const chunks: Blob[] = [];
      const t0 = Date.now();
      r.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      r.onerror = (e) => {
        toast(`Recording failed: ${(e as unknown as { error?: Error }).error?.message ?? 'unknown error'}`);
        rs = { ...initial };
        releaseMic();
      };
      r.onstop = () => {
        const blob = new Blob(chunks, { type: r.mimeType || mime || 'audio/webm' });
        const cancelled = discard;
        releaseMic();
        const v = verdict(Date.now() - t0, blob.size, cancelled);
        if (v === 'send') {
          const run = { ...pick };
          sendVoice(blob, photos.length || docs.length ? sendAttachments() : undefined, run);
          resetPick();
        }
        else if (v === 'too-short') toast('Too short, record a little longer');
        else if (v === 'empty') toast('No audio was captured, try again');
      };
      // the system can end the mic (call, Siri, another app): stop and keep what we have
      s.getAudioTracks()[0]?.addEventListener('ended', () => rs.phase === 'recording' && run([{ ...initial }, 'stop']));
      rec = r;
      discard = false;
      r.start();
      run(started(rs, Date.now()));
    } catch (e) {
      rs = { ...initial };
      releaseMic();
      // a mic that shows up after the timeout must still be released
      gum?.then((late) => late !== stream && late.getTracks().forEach((t) => t.stop())).catch(() => {});
      const name = (e as Error)?.name;
      toast(
        name === 'NotAllowedError'
          ? 'Microphone permission denied. Allow it in Settings for this app.'
          : `Microphone unavailable: ${(e as Error)?.message ?? e}`,
      );
    }
  }
  function finish(drop: boolean) {
    if (!rec) return; // still starting: begin() sees the phase change and releases the mic
    discard = drop;
    try {
      if (rec.state !== 'inactive') rec.stop();
      else releaseMic();
    } catch {
      releaseMic();
    }
  }
  // tap (click) to start, tap again to stop and send: the same for touch, mouse and keyboard
  function micTap() {
    run(press(rs));
  }
  // ⌘/Ctrl+J records, Enter stops and sends, Esc cancels (lib/recorder.ts key())
  function onWinKey(e: KeyboardEvent) {
    if (!host) return;
    const el = e.target as HTMLElement;
    const typing = el !== ta && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);
    const [next, action, swallow] = key(rs, e, typing);
    if (!swallow) return;
    e.preventDefault();
    run([next, action]);
    if (action === 'stop' || action === 'cancel') tick().then(() => ta?.focus());
  }
  const started_ = $derived(rs.startedAt);
  const btn = $derived(buttons(rs.phase, !!text.trim(), !!(photos.length || docs.length)));
  const recTime = $derived(recording ? Math.max(0, Math.floor((store.now - started_) / 1000)) : 0);
</script>

<svelte:window onpaste={onPaste} onkeydown={onWinKey} />

<div
  class="safe-bottom composer-pad relative border-t border-line bg-panel/90 px-3 pt-2 backdrop-blur md:px-6"
  role="region"
  aria-label="Composer"
  ondragover={onDragOver}
  ondragleave={() => (dragging = false)}
  ondrop={onDrop}
>
  {#if dragging}
    <div class="pointer-events-none absolute inset-1 z-10 flex items-center justify-center rounded-xl border-2 border-dashed border-accent/60 bg-accent-soft/80 text-[12px] text-accent">
      Drop photos or files to attach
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

    {#if emoList.length}
      <div class="absolute bottom-full left-0 mb-2 w-64 max-w-full overflow-hidden rounded-xl border border-line bg-raised p-1 shadow-lg" role="listbox" aria-label="Emoji">
        {#each emoList as e, i (e.name)}
          <button
            class="flex w-full items-center gap-2 rounded-lg px-2 py-1 text-left {i === hi ? 'bg-accent-soft' : 'hover:bg-line/40'}"
            role="option"
            aria-selected={i === hi}
            onpointerdown={(ev) => ev.preventDefault()}
            onmouseenter={() => (hi = i)}
            onclick={() => pickEmoji(e)}
          >
            <span class="w-5 text-center text-[15px] leading-none">{e.emoji}</span>
            <span class="truncate font-mono text-[11.5px] text-mute">:{e.name}:</span>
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

    {#if runOpen}
      <div class="mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-line bg-raised px-2.5 py-1.5 text-[11px]">
        {#each [['Subagent model', 'model', MODELS], ['Effort', 'effort', LEVELS]] as [label, k, opts] (k)}
          <div class="flex items-center gap-1">
            <span class="text-mute">{label}</span>
            {#each opts as o (o)}
              <button
                class="rounded-full px-1.5 py-0.5 {pick[k as 'model' | 'effort'] === o ? 'bg-accent-soft text-accent' : 'text-mute hover:text-ink'}"
                onclick={() => (pick[k as 'model' | 'effort'] = o)}
              >{o || 'default'}</button>
            {/each}
          </div>
        {/each}
        <button class="ml-auto text-mute hover:text-ink" onclick={() => (runOpen = false)} aria-label="Close model and effort"><X size={12} /></button>
      </div>
    {/if}

    {#if toName && host}
      <div class="mb-1.5 flex items-center gap-2 rounded-lg border-l-2 px-2.5 py-1 text-[11.5px]" style="border-left-color: hsl({workerHue(toName)} 35% 55% / 0.7); background: hsl({workerHue(toName)} 35% 55% / 0.1)" data-to-agent>
        <Bot size={13} class="shrink-0" style="color: hsl({workerHue(toName)} 40% 62%)" />
        <span class="min-w-0 flex-1 truncate text-mute" title={toId ? `Sent as: tell agent ${toId}` : reopenId ? `Ended: sent as tell agent ${reopenId}, which reopens it` : 'Not running: goes to the assistant, tagged with this agent'}>
          To agent <span class="text-ink">{toName}</span>{#if reopenId}<span> (ended, reopens {toName})</span>{:else if !toId}<span> (not running, goes to the assistant)</span>{/if}
        </span>
        <button class="flex items-center gap-1 text-mute hover:text-ink" onclick={() => clearFilter(host.name, viewOf(host.name))} title="Deselect the agent: messages go to the assistant" aria-label="Deselect agent"><X size={13} /></button>
      </div>
    {/if}

    {#if store.replyTo}
      <div class="mb-1.5 flex items-center gap-2 rounded-lg border-l-2 border-accent bg-accent-soft/60 px-2.5 py-1 text-[11.5px]">
        <span class="text-accent">Reply</span>
        <span class="min-w-0 flex-1 truncate text-mute">{plain(store.replyTo.html) || store.replyTo.text || store.replyTo.files?.[0]?.name || 'voice note'}</span>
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

    {#if docs.length}
      <div class="no-scrollbar mb-2 flex gap-1.5 overflow-x-auto">
        {#each docs as f, i (f)}
          <div class="flex max-w-56 shrink-0 items-center gap-1.5 rounded-lg border border-line bg-raised py-1 pr-1 pl-2 text-[11.5px]">
            <FileText size={13} class="shrink-0 text-accent/80" />
            <span class="min-w-0 truncate">{f.name}</span>
            <span class="shrink-0 text-[10.5px] text-mute">{fileSize(f.size)}</span>
            <button class="rounded-full p-0.5 text-mute hover:text-danger" onclick={() => docs.splice(i, 1)} aria-label="Remove file"><X size={12} /></button>
          </div>
        {/each}
      </div>
    {/if}

    <div class="flex flex-wrap items-end gap-1 sm:flex-nowrap">
      <!-- on phones the tool buttons get their own row so the text box has the full width -->
      <div class="flex w-full items-center gap-1 sm:contents">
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
      <button
        class="mb-0.5 rounded-full p-2 text-mute hover:bg-line/50 hover:text-accent disabled:opacity-40"
        title="Attach files (PDF, documents, any type, max 25 MB)"
        aria-label="Attach files"
        disabled={!host}
        onclick={() => docPicker?.click()}
      ><Paperclip size={17} /></button>
      <input bind:this={docPicker} type="file" multiple class="hidden" onchange={onPickFiles} />
      <button
        class="mb-0.5 flex items-center gap-1 rounded-full p-2 hover:bg-line/50 hover:text-accent disabled:opacity-40 {pick.model || pick.effort ? 'text-accent' : 'text-mute'}"
        title="Model and effort for this message's subagents"
        aria-label="Model and effort"
        disabled={!host}
        onclick={() => (runOpen = !runOpen)}
      >{#if pick.effort}<EffortIcon level={pick.effort} size={15} />{:else}<Cpu size={17} />{/if}{#if pick.model}<span class="text-[10.5px]">{pick.model}</span>{/if}</button>
      </div>
      <div class="flex min-h-10 min-w-0 flex-1 items-center rounded-2xl border border-line bg-raised px-3.5 focus-within:border-accent/50">
        {#if recording}
          <div class="flex flex-1 items-center gap-2 py-2.5 text-[13px] text-danger">
            <span class="size-2 animate-pulse rounded-full bg-danger"></span>
            Recording {Math.floor(recTime / 60)}:{String(recTime % 60).padStart(2, '0')}
            <button
              class="ml-auto flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-[11px] text-mute hover:text-ink"
              title="Cancel (Esc)"
              onclick={() => run(cancel(rs))}
            ><X size={12} /> Cancel</button>
          </div>
        {:else}
          <textarea
            id="composer-input"
            bind:this={ta}
            bind:value={text}
            onkeydown={onKey}
            oninput={onInput}
            onkeyup={syncCaret}
            onclick={syncCaret}
            onblur={syncCaret}
            rows="1"
            placeholder={!host ? 'Pick an assistant' : photos.length || docs.length ? 'Add a caption…' : toName ? `Message agent ${toName}…` : `Message ${thread ?? host.name}…`}
            disabled={!host}
            class="max-h-[200px] w-0 min-w-0 flex-1 resize-none bg-transparent py-2.5 text-[16px] leading-snug outline-none placeholder:text-mute/70 md:text-[13px]"
          ></textarea>
        {/if}
      </div>
      {#if btn.send}
        <button
          class="mb-0.5 rounded-full bg-accent p-2.5 text-panel shadow-sm transition-transform active:scale-95"
          onclick={submit}
          use:longpress={() => (store.palette = 'commands')}
          aria-label="Send"
        ><ArrowUp size={17} /></button>
      {/if}
      {#if btn.mic}
        <button
          class="mb-0.5 touch-manipulation rounded-full p-2.5 shadow-sm transition-all select-none
            {recording ? 'scale-110 bg-danger text-panel' : starting ? 'animate-pulse bg-accent text-panel' : btn.send ? 'border border-line bg-raised text-accent' : 'bg-accent text-panel'}"
          data-mic
          onclick={micTap}
          oncontextmenu={(e) => e.preventDefault()}
          disabled={!host}
          title={recording ? 'Stop and send (Enter)' : isTouch() ? 'Tap to record, tap again to send' : 'Record voice (⌘/Ctrl+J)'}
          aria-label="Voice"
        >{#if recording}<Square size={17} />{:else}<Mic size={17} />{/if}</button>
      {/if}
    </div>
  </div>
</div>
