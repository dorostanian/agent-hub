import type { Command } from './types';

export const NAME_RE = /^[a-z0-9_-]{1,32}$/;

export function newCommand(): Command {
  return { name: '', description: '', icon: 'zap', text: '', action: null, confirm: false, args: null, pinned: false };
}

/** The Settings draft is copied from the host only when the panel opens or the host changes.
 * Host updates over SSE (state, activity, every few seconds) replace the host object; reloading
 * the draft on those wiped unsaved rows. */
export function draftKey(open: boolean, host: string | null | undefined): string | null {
  return open && host ? host : null;
}

/** A row nothing was typed into yet: dropped on save instead of blocking it. */
export const isBlank = (c: Command) => !c.name.trim() && !c.text.trim() && !c.description.trim();

/** What Save sends: blank rows dropped, empty args as null. */
export function cleanCommands(draft: Command[]): Command[] {
  return draft.filter((c) => !isBlank(c)).map((c) => ({ ...c, name: c.name.trim(), args: c.args || null }));
}

export function validCommands(list: Command[]): boolean {
  return list.every((c) => NAME_RE.test(c.name)) && new Set(list.map((c) => c.name)).size === list.length;
}
