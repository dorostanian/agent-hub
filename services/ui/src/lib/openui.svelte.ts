/** OpenUI: an assistant's ```openui block (an OpenUI Lang program, see openui.com) drawn as small
 * components inside the chat bubble. On by default, switched per device; off shows the block as
 * the plain code it is. The program is only parsed into the components below, never run. A card
 * or Button with an action sends that text once per message, like a button tap. */
import { createLibrary, defineComponent, Renderer } from '@openuidev/svelte-lang';
import { getContext, mount, unmount } from 'svelte';
import { z } from 'zod';
import Badge from '../components/openui/Badge.svelte';
import Button from '../components/openui/Button.svelte';
import Card from '../components/openui/Card.svelte';
import Progress from '../components/openui/Progress.svelte';
import Stack from '../components/openui/Stack.svelte';
import Stat from '../components/openui/Stat.svelte';
import Table from '../components/openui/Table.svelte';
import Text from '../components/openui/Text.svelte';
import { chosenOf, tapText } from './openuiTap';
import type { Msg } from './types';

const KEY = 'openui-off';

function load(): boolean {
  try {
    return localStorage.getItem(KEY) !== '1';
  } catch {
    return true;
  }
}

export const openui = $state({ on: load() });

export function setOpenui(on: boolean) {
  openui.on = on;
  try {
    if (on) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, '1');
  } catch {
    /* private mode */
  }
}

const TONES: Record<string, string> = { good: 'text-idle', bad: 'text-danger', warn: 'text-busy', info: 'text-accent' };
export const tone = (t?: string) => (t && TONES[t]) || '';

const toneArg = z.enum(['good', 'bad', 'warn', 'info']).optional();
const kids = z.array(z.any()).optional();
export const library = createLibrary({
  root: 'Stack',
  components: [
    defineComponent({ name: 'Stack', props: z.object({ children: kids, direction: z.enum(['row', 'column']).optional() }), description: 'Children in a column (default) or a wrapping row', component: Stack }),
    defineComponent({ name: 'Card', props: z.object({ title: z.union([z.string(), z.array(z.any())]).optional(), children: kids, action: z.string().optional() }), description: 'A titled box; with an action, a tap sends it', component: Card }),
    defineComponent({ name: 'Text', props: z.object({ text: z.string(), tone: toneArg }), description: 'A line or paragraph of text', component: Text }),
    defineComponent({ name: 'Stat', props: z.object({ label: z.string(), value: z.union([z.string(), z.number()]), hint: z.string().optional(), tone: toneArg }), description: 'A labelled number', component: Stat }),
    defineComponent({ name: 'Badge', props: z.object({ text: z.string(), tone: toneArg }), description: 'A small pill', component: Badge }),
    defineComponent({ name: 'Progress', props: z.object({ label: z.string(), value: z.number() }), description: 'A 0-100 progress bar', component: Progress }),
    defineComponent({ name: 'Button', props: z.object({ label: z.string(), action: z.string().optional(), tone: toneArg }), description: 'A tap sends the action (or the label)', component: Button }),
    defineComponent({ name: 'Table', props: z.object({ columns: z.array(z.string()), rows: z.array(z.array(z.any())) }), description: 'A table of rows', component: Table }),
  ],
});

/** Taps for one message's blocks: `chosen` is null while it is open, else the action sent. */
export type OpenuiTap = { readonly chosen: string | null; send: (action: string) => void };
const TAP = Symbol('openui-tap');
/** The tap of the message being drawn; undefined where taps are off (not an assistant message). */
export const useTap = () => getContext<OpenuiTap | undefined>(TAP);

/** Taps for an assistant message: one per message, shown chosen at once, sent like a button. */
export function msgTap(msg: () => Msg, send: (m: Msg, action: string) => Promise<boolean>): OpenuiTap {
  let sending = $state<string | null>(null);
  return {
    get chosen() {
      return chosenOf(msg().answer) ?? sending;
    },
    send(action) {
      const text = tapText(action);
      if (!text || this.chosen !== null) return;
      sending = text;
      send(msg(), text).then((ok) => {
        if (!ok) sending = null;
      });
    },
  };
}

/** The program text of a <pre class="openui">, without the copy button the bubble adds. */
function source(pre: HTMLElement): string {
  const c = pre.cloneNode(true) as HTMLElement;
  c.querySelectorAll('.copy-btn').forEach((b) => b.remove());
  return c.textContent ?? '';
}

/** A parse worth drawing: a root and no errors (an error drops a prop, so the code stays shown). */
export const drawable = (r: { root?: unknown; meta?: { errors?: unknown[] } } | null) => !!r?.root && !r.meta?.errors?.length;

/** Svelte action on a message body: each ```openui block gets its components drawn in its place
 * while `on`; a block that renders nothing stays as code. `tap` makes actions tappable. */
export function openuiBlocks(node: HTMLElement, opts: { on: boolean; tap?: OpenuiTap }) {
  let shown: { pre: HTMLElement; box: HTMLElement; app: Record<string, unknown> }[] = [];
  const clear = () => {
    for (const s of shown) {
      unmount(s.app);
      s.box.remove();
      s.pre.hidden = false;
    }
    shown = [];
  };
  const draw = ({ on, tap }: { on: boolean; tap?: OpenuiTap }) => {
    clear();
    if (!on) return;
    node.querySelectorAll<HTMLElement>('pre.openui').forEach((pre) => {
      const box = document.createElement('div');
      box.className = 'openui my-1';
      pre.before(box);
      const app = mount(Renderer, {
        target: box,
        context: new Map([[TAP, tap]]),
        props: {
          response: source(pre),
          library,
          onParseResult: (r) => {
            // nothing to draw, or props dropped by errors: keep the code visible
            const ok = drawable(r);
            pre.hidden = ok;
            box.hidden = !ok;
          },
        },
      });
      shown.push({ pre, box, app });
    });
  };
  draw(opts);
  return { update: draw, destroy: clear };
}
