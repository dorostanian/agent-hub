/** Message HTML laid out for reading: every line its own block, "1. " / "2) " / "• " / "- " lines
 * as list rows with a hanging indent, a gap for blank lines, room between list items (more when
 * they run long) and break points after "/" "." "_" in long inline code. <pre>, <table> and
 * <blockquote> stay as they are; one right under a list item belongs to that item. A table gets a
 * scroll box of its own (see `scrollBox`). */

type Row = { t: 'blank' } | { t: 'line' | 'block'; html: string };
type Item = {
  kind: 'ln' | 'li' | 'block';
  html: string;
  /** blank line(s) before it */
  gap: boolean;
  level: number;
  mark: string;
  /** marker width in ch, the same for every item of a list at one level */
  mk: number;
  loose: boolean;
  title: boolean;
  lead: boolean;
};

const BLOCKS = new Set(['pre', 'table', 'blockquote']);
const TOKEN = /<(\/?)([a-z][\w-]*)\b[^>]*>|[^<]+|</gi;
// leading spaces (nesting), opening inline tags, then the marker and a space
const MARK = /^([ \t]*)((?:<(?:b|strong|i|em|u)\b[^>]*>)*)\s*([•◦▪·*–-]|\d{1,3}[.)])\s+(?=\S)/;
const BOLD_LINE = /^([^<]{0,12})<(b|strong)>((?:(?!<\/\2>)[\s\S])*)<\/\2>\s*$/;
const CODE = /<code\b([^>]*)>([^<]*)<\/code>/g;
const CELL = /(<t([dh])\b[^>]*>)([\s\S]*?)(<\/t\2>)/gi;
/** a list item longer than this likely wraps, so its list gets more room between items */
const LONG = 90;
const LEAD_MAX = 60;

const text = (html: string) => html.replace(/<[^>]*>/g, '').replace(/&[#\w]+;/g, '_');
const visible = (html: string) => text(html).trim() !== '';

/** A table scrolls sideways as a whole inside its own box; each cell's content sits in a span whose
 * max-width caps the column, so long text wraps instead of widening the table (and its sticky
 * label column) past the bubble. */
function scrollBox(name: string, html: string): string {
  return name === 'table' ? `<div class="tbl">${html.replace(CELL, '$1<span class="c">$3</span>$4')}</div>` : html;
}

/** Lines (split on newlines and <br>, inline tags closed and reopened across the split) and blocks. */
function rows(html: string): Row[] {
  const out: Row[] = [];
  const open: { name: string; tag: string }[] = [];
  let line = '';
  let block = '';
  let inBlock = '';
  let depth = 0;
  let afterBlock = false;
  const endLine = () => {
    const blank = !visible(line);
    // the newline right after a block only ends the block's line
    if (!(blank && afterBlock)) out.push(blank ? { t: 'blank' } : { t: 'line', html: line + open.map((o) => `</${o.name}>`).reverse().join('') });
    afterBlock = false;
    line = open.map((o) => o.tag).join('');
  };
  for (const [tok, slash, raw] of html.matchAll(TOKEN)) {
    const name = raw?.toLowerCase();
    if (depth) {
      block += tok;
      if (name === inBlock) depth += slash ? -1 : 1;
      if (!depth) {
        out.push({ t: 'block', html: scrollBox(inBlock, block) });
        afterBlock = true;
      }
    } else if (!name) {
      tok.split(/\r?\n/).forEach((part, i) => {
        if (i) endLine();
        line += part;
      });
    } else if (BLOCKS.has(name) && !slash) {
      if (visible(line)) endLine();
      inBlock = name;
      depth = 1;
      block = tok;
    } else if (name === 'br') endLine();
    else {
      if (!slash) open.push({ name, tag: tok });
      else {
        const i = open.map((o) => o.name).lastIndexOf(name);
        if (i >= 0) open.splice(i, 1);
      }
      line += tok;
    }
  }
  if (depth) out.push({ t: 'block', html: scrollBox(inBlock, block) });
  if (visible(line)) out.push({ t: 'line', html: line });
  return out;
}

/** Break points in long inline code (paths, URLs, dotted keys), except code that is only a link. */
function soften(html: string): string {
  return html.replace(CODE, (all, attrs: string, body: string) =>
    /^\s*https?:\/\/\S+\s*$/.test(body)
      ? all
      : `<code${attrs}>${body.replace(/\S{20,}/g, (run) => run.replace(/([/._:=?])(?=\S)/g, '$1<wbr>'))}</code>`,
  );
}

function items(html: string): Item[] {
  const out: Item[] = [];
  let gap = false;
  const base = { gap: false, level: 0, mark: '', mk: 0, loose: false, title: false, lead: false };
  for (const r of rows(html)) {
    if (r.t === 'blank') {
      gap = out.length > 0;
      continue;
    }
    const prev = out.at(-1);
    if (r.t === 'block' && prev?.kind === 'li' && !gap) {
      prev.html += r.html;
      continue;
    }
    const m = r.t === 'line' ? MARK.exec(r.html) : null;
    if (r.t === 'block') out.push({ ...base, kind: 'block', html: r.html, gap });
    else if (m) {
      const mark = /\d/.test(m[3]) ? m[3] : '•';
      const level = Math.min(Math.floor(m[1].replace(/\t/g, '  ').length / 2), 4);
      out.push({ ...base, kind: 'li', html: soften(m[2] + r.html.slice(m[0].length)), gap, level, mark });
    } else out.push({ ...base, kind: 'ln', html: soften(r.html), gap });
    gap = false;
  }
  return out;
}

/** Top margin class: s1 small, s2 between kinds and long items, s3 for a blank line. */
function space(list: Item[], i: number): string {
  const it = list[i];
  const prev = list[i - 1];
  if (!prev) return '';
  if (it.gap) return 's3';
  if (prev.title) return 's2';
  if (it.kind === 'block' || prev.kind === 'block') return '';
  if (it.kind === 'li' && prev.kind === 'li') return it.level === 0 && it.loose ? 's2' : 's1';
  return it.kind === prev.kind ? '' : 's2';
}

export function layout(html: string): string {
  const list = items(html);
  // a list run: consecutive items, blank lines between them allowed
  for (let i = 0; i < list.length; ) {
    let j = i;
    while (list[j]?.kind === 'li') j++;
    const run = list.slice(i, j);
    const loose = run.some((it) => it.level === 0 && text(it.html).length > LONG);
    const width = new Map<number, number>();
    for (const it of run) {
      const digits = it.mark.replace(/\D/g, '').length;
      width.set(it.level, Math.max(width.get(it.level) ?? 0, digits ? digits + 1.3 : 1.6));
    }
    for (const it of run) Object.assign(it, { loose, mk: width.get(it.level) });
    i = Math.max(j, i + 1);
  }
  // a title: an all-bold first line, or a short first line ending in ":" that opens a list
  const [first, next] = list;
  if (first?.kind === 'ln' && next) {
    const bold = BOLD_LINE.exec(first.html);
    const plain = text(first.html).trim();
    if (bold && !/[\p{L}\p{N}]/u.test(bold[1])) first.title = true;
    else if (plain.endsWith(':') && next.kind === 'li') Object.assign(first, { title: true, lead: plain.length <= LEAD_MAX });
  }
  return list
    .map((it, i) => {
      const cls = [it.kind === 'block' ? '' : it.kind, space(list, i), it.lead ? 'lead' : ''].filter(Boolean).join(' ');
      if (it.kind === 'block') return cls ? it.html.replace(/^<([a-z]+)( class=")?/i, (_, tag, has) => `<${tag} class="${cls}${has ? ' ' : '"'}`) : it.html;
      if (it.kind === 'ln') return `<div class="${cls}">${it.html}</div>`;
      const style = `--mk:${it.mk}ch${it.level ? `;--lv:${it.level}` : ''}`;
      return `<div class="${cls}" style="${style}"><span class="mk">${it.mark} </span>${it.html}</div>`;
    })
    .join('');
}
