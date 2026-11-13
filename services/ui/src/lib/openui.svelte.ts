/** OpenUI: an assistant's ```openui block (an OpenUI Lang program, see openui.com) drawn as small
 * components inside the chat bubble. On by default, switched per device; off shows the block as
 * the plain code it is. The program is only parsed into the components below, never run. */
import { createLibrary, defineComponent, Renderer } from '@openuidev/svelte-lang';
import { mount, unmount } from 'svelte';
import { z } from 'zod';
import Badge from '../components/openui/Badge.svelte';
import Card from '../components/openui/Card.svelte';
import Progress from '../components/openui/Progress.svelte';
import Stack from '../components/openui/Stack.svelte';
import Stat from '../components/openui/Stat.svelte';
import Table from '../components/openui/Table.svelte';
import Text from '../components/openui/Text.svelte';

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
    defineComponent({ name: 'Card', props: z.object({ title: z.string().optional(), children: kids }), description: 'A titled box', component: Card }),
    defineComponent({ name: 'Text', props: z.object({ text: z.string(), tone: toneArg }), description: 'A line or paragraph of text', component: Text }),
    defineComponent({ name: 'Stat', props: z.object({ label: z.string(), value: z.union([z.string(), z.number()]), hint: z.string().optional(), tone: toneArg }), description: 'A labelled number', component: Stat }),
    defineComponent({ name: 'Badge', props: z.object({ text: z.string(), tone: toneArg }), description: 'A small pill', component: Badge }),
    defineComponent({ name: 'Progress', props: z.object({ label: z.string(), value: z.number() }), description: 'A 0-100 progress bar', component: Progress }),
    defineComponent({ name: 'Table', props: z.object({ columns: z.array(z.string()), rows: z.array(z.array(z.any())) }), description: 'A table of rows', component: Table }),
  ],
});

/** The program text of a <pre class="openui">, without the copy button the bubble adds. */
function source(pre: HTMLElement): string {
  const c = pre.cloneNode(true) as HTMLElement;
  c.querySelectorAll('.copy-btn').forEach((b) => b.remove());
  return c.textContent ?? '';
}

/** Svelte action on a message body: each ```openui block gets its components drawn in its place
 * while `on`; a block that renders nothing stays as code. */
export function openuiBlocks(node: HTMLElement, on: boolean) {
  let shown: { pre: HTMLElement; box: HTMLElement; app: Record<string, unknown> }[] = [];
  const clear = () => {
    for (const s of shown) {
      unmount(s.app);
      s.box.remove();
      s.pre.hidden = false;
    }
    shown = [];
  };
  const draw = (enabled: boolean) => {
    clear();
    if (!enabled) return;
    node.querySelectorAll<HTMLElement>('pre.openui').forEach((pre) => {
      const box = document.createElement('div');
      box.className = 'openui my-1';
      pre.before(box);
      const app = mount(Renderer, {
        target: box,
        props: {
          response: source(pre),
          library,
          onParseResult: (r) => {
            // nothing to draw (no root, unknown components): keep the code visible
            pre.hidden = !!r?.root;
          },
        },
      });
      shown.push({ pre, box, app });
    });
  };
  draw(on);
  return { update: draw, destroy: clear };
}
