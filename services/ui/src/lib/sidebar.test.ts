import assert from 'node:assert/strict';
import { test } from 'node:test';
import { hostLabel, isSidebarShortcut, loadSidebarHidden, saveSidebarHidden } from './sidebar.ts';

const key = (k: string, mods: Partial<{ metaKey: boolean; ctrlKey: boolean; shiftKey: boolean; altKey: boolean }> = {}) => ({
  key: k,
  metaKey: false,
  ctrlKey: false,
  shiftKey: false,
  altKey: false,
  ...mods,
});

test('Cmd/Ctrl+B toggles the sidebar, nothing else does', () => {
  assert.equal(isSidebarShortcut(key('b', { metaKey: true })), true);
  assert.equal(isSidebarShortcut(key('B', { ctrlKey: true })), true);
  assert.equal(isSidebarShortcut(key('b')), false);
  assert.equal(isSidebarShortcut(key('b', { metaKey: true, shiftKey: true })), false);
  assert.equal(isSidebarShortcut(key('b', { ctrlKey: true, altKey: true })), false);
  assert.equal(isSidebarShortcut(key('k', { metaKey: true })), false);
});

test('choice round-trips through localStorage', () => {
  const mem = new Map<string, string>();
  const g = globalThis as { localStorage?: unknown };
  g.localStorage = {
    getItem: (k: string) => mem.get(k) ?? null,
    setItem: (k: string, v: string) => mem.set(k, v),
    removeItem: (k: string) => mem.delete(k),
  };
  try {
    assert.equal(loadSidebarHidden(), false);
    saveSidebarHidden(true);
    assert.equal(loadSidebarHidden(), true);
    saveSidebarHidden(false);
    assert.equal(loadSidebarHidden(), false);
    assert.equal(mem.size, 0);
  } finally {
    delete g.localStorage;
  }
});

test('storage errors are swallowed', () => {
  // no localStorage in node: reads say shown, writes do nothing
  assert.equal(loadSidebarHidden(), false);
  assert.doesNotThrow(() => saveSidebarHidden(true));
});

test('hostLabel shows the display name, falls back to the name', () => {
  assert.equal(hostLabel({ name: 'amin', display_name: 'MacBook' }), 'MacBook');
  assert.equal(hostLabel({ name: 'amin', display_name: null }), 'amin');
  assert.equal(hostLabel({ name: 'amin', display_name: '' }), 'amin');
  assert.equal(hostLabel({ name: 'amin' }), 'amin');
});
