import { readAloud } from './readaloud';
import type { Msg } from './types';

/** Which message is being read aloud, and whether its audio is still loading. One at a time. */
export const reading = $state({ id: null as number | null, phase: 'idle' as 'idle' | 'loading' | 'playing' });

// 0.05 s of silence: played inside the tap so iOS lets the same element play the real audio later
const SILENT =
  'data:audio/wav;base64,UklGRigAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQQAAAAAAAAA';

let audio: HTMLAudioElement | null = null;
let url: string | null = null;
let run = 0;

function element(): HTMLAudioElement {
  if (!audio) {
    audio = new Audio();
    // the silent unlock clip ends too: only the message audio ends the reading
    audio.onended = () => url && audio?.src === url && done();
  }
  return audio;
}

function done() {
  reading.id = null;
  reading.phase = 'idle';
  if (url) URL.revokeObjectURL(url);
  url = null;
}

export function stopReading() {
  run++;
  audio?.pause();
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  done();
}

function browserSpeak(text: string, mine: number) {
  if (!('speechSynthesis' in window)) return done();
  const u = new SpeechSynthesisUtterance(text);
  u.onend = u.onerror = () => mine === run && done();
  speechSynthesis.speak(u);
  reading.phase = 'playing';
}

/** Tap on the speaker: read this message aloud, or stop it when it is already loading or playing. */
export function toggleRead(m: Msg) {
  if (reading.id === m.id) return stopReading();
  stopReading();
  const mine = ++run;
  const el = element();
  el.src = SILENT;
  el.play().catch(() => {});
  reading.id = m.id;
  reading.phase = 'loading';
  readAloud(m.id, m.html ?? '', m.text ?? '', {
    fetchSpeech: (id) => fetch(`/api/messages/${id}/speech`, { method: 'POST' }),
    play: async (blob) => {
      if (mine !== run) return;
      url = URL.createObjectURL(blob);
      el.src = url;
      await el.play();
      reading.phase = 'playing';
    },
    fallback: (text) => browserSpeak(text, mine),
    aborted: () => mine !== run,
  }).then((how) => {
    if (how === 'none' && mine === run) done();
  });
}
