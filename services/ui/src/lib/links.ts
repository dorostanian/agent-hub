/** A message (#w12), peer message (#p12) or thread (t5) reference in message text. */
export type Ref = { kind: 'msg' | 'peer' | 'thread'; id: number };
export type Part = string | { url: string } | { ref: Ref; text: string };
/** Thread ids of the chat, so `t5` links only when that thread exists, and how to open a ref. */
export type RefOpts = { threads: number[]; open: (ref: Ref) => void };

// a web link, or a ref on its own (not inside a word, path, "#t5x" or "t3.micro")
const TOKEN = /(https?:\/\/[^\s<>"'`]+)|(^|[^\w#&/.-])(?:#([wp])(\d+)|#?t(\d+))(?![\w-]|\.\w)/g;
const count = (s: string, ch: string) => s.split(ch).length - 1;

/** Trailing punctuation belongs to the sentence; a ")" or "]" only stays when it closes one in the link. */
function trimUrl(url: string): string {
  while (/[.,;:!?)\]]$/.test(url)) {
    const c = url.at(-1)!;
    const open = c === ')' ? '(' : c === ']' ? '[' : '';
    if (open && count(url, open) >= count(url, c)) break;
    url = url.slice(0, -1);
  }
  return url;
}

/** Text split into plain runs, web links and refs. `threads` null = web links only. */
export function linkParts(text: string, threads: readonly number[] | null): Part[] {
  const out: Part[] = [];
  let last = 0;
  for (const m of text.matchAll(TOKEN)) {
    let start = m.index;
    let part: Part;
    if (m[1]) {
      part = { url: trimUrl(m[1]) };
    } else {
      if (!threads) continue;
      start += m[2].length;
      const ref: Ref = m[4]
        ? { kind: m[3] === 'p' ? 'peer' : 'msg', id: Number(m[4]) }
        : { kind: 'thread', id: Number(m[5]) };
      if (ref.kind === 'thread' && !threads.includes(ref.id)) continue;
      part = { ref, text: m[0].slice(m[2].length) };
    }
    if (start > last) out.push(text.slice(last, start));
    out.push(part);
    last = start + ('url' in part ? part.url : part.text).length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export const refAttr = (r: Ref) => `${r.kind}:${r.id}`;
export function parseRef(attr: string): Ref {
  const [kind, id] = attr.split(':');
  return { kind: kind as Ref['kind'], id: Number(id) };
}

function anchor(p: Exclude<Part, string>): HTMLAnchorElement {
  const a = document.createElement('a');
  if ('url' in p) {
    a.href = p.url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.textContent = p.url;
  } else {
    a.href = `#${p.ref.kind === 'thread' ? 't' : 'm'}${p.ref.id}`;
    a.dataset.ref = refAttr(p.ref);
    a.textContent = p.text;
  }
  return a;
}

/** Bare web links (and, with `refs`, #w/#p/t refs) in `root` become links, in place.
 * Links, code blocks and inline code stay as they are, except inline code that is only a link. */
export function linkify(root: HTMLElement, refs?: RefOpts) {
  root.querySelectorAll('code').forEach((c) => {
    const url = c.textContent?.trim() ?? '';
    if (c.children.length || c.closest('a, pre') || !/^https?:\/\/\S+$/.test(url)) return;
    const a = anchor({ url });
    a.textContent = c.textContent;
    c.replaceChildren(a);
  });
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const texts: Text[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.parentElement?.closest('a, pre, code, button')) texts.push(n as Text);
  }
  for (const t of texts) {
    const parts = linkParts(t.data, refs ? refs.threads : null);
    if (parts.some((p) => typeof p !== 'string')) t.replaceWith(...parts.map((p) => (typeof p === 'string' ? p : anchor(p))));
  }
}
