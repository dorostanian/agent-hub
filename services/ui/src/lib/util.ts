export const ts = (iso: string | null) => (iso ? new Date(iso).getTime() : 0);

export function elapsed(from: string | null, now: number): string {
  if (!from) return '';
  const s = Math.max(0, Math.floor((now - ts(from)) / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, '0')}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`;
}

export function clock(iso: string): string {
  const d = new Date(iso);
  const same = new Date().toDateString() === d.toDateString();
  return same
    ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function plain(html: string): string {
  const el = document.createElement('div');
  el.innerHTML = html;
  return el.textContent ?? '';
}

export async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    /* clipboard needs https or localhost */
  }
}

/** Svelte action: copy buttons on <pre>, click-to-copy on inline <code>. */
export function enhance(node: HTMLElement) {
  const decorate = () => {
    node.querySelectorAll('pre').forEach((pre) => {
      if (pre.querySelector('.copy-btn')) return;
      const b = document.createElement('button');
      b.className = 'copy-btn';
      b.textContent = 'copy';
      b.onclick = (e) => {
        e.stopPropagation();
        copy(pre.innerText.replace(/copy$/, '').trimEnd());
        b.textContent = 'copied';
        setTimeout(() => (b.textContent = 'copy'), 1200);
      };
      pre.appendChild(b);
    });
  };
  const onClick = (e: MouseEvent) => {
    const t = e.target as HTMLElement;
    if (t.tagName === 'CODE' && t.parentElement?.tagName !== 'PRE') copy(t.innerText);
  };
  decorate();
  const obs = new MutationObserver(decorate);
  obs.observe(node, { childList: true, subtree: true });
  node.addEventListener('click', onClick);
  return {
    destroy() {
      obs.disconnect();
      node.removeEventListener('click', onClick);
    },
  };
}

export function speak(text: string) {
  if (!('speechSynthesis' in window)) return;
  speechSynthesis.cancel();
  speechSynthesis.speak(new SpeechSynthesisUtterance(text.slice(0, 4000)));
}

/** Svelte action: call `fn` after a 500 ms touch hold. */
export function longpress(node: HTMLElement, fn: () => void) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const start = (e: PointerEvent) => {
    if (e.pointerType !== 'touch') return;
    timer = setTimeout(() => {
      navigator.vibrate?.(10);
      fn();
    }, 500);
  };
  const cancel = () => clearTimeout(timer);
  node.addEventListener('pointerdown', start);
  node.addEventListener('pointerup', cancel);
  node.addEventListener('pointermove', cancel);
  node.addEventListener('pointercancel', cancel);
  return {
    update(next: () => void) {
      fn = next;
    },
    destroy: cancel,
  };
}
