import assert from 'node:assert/strict';
import { test } from 'node:test';
import { attachmentStore, type Db, type Held } from './attachments.ts';

const file = (name: string, type = 'application/pdf') => new File(['x'], name, { type });
const held = (photos: File[] = [], docs: File[] = []): Held => ({ photos, docs });

/** A Db that keeps what it is given, like IndexedDB between reloads. */
function fakeDb() {
  const rows = new Map<string, Held>();
  const calls = { put: 0, del: 0 };
  const db: Db = {
    all: async () => [...rows],
    put: async (h, v) => void (calls.put++, rows.set(h, v)),
    del: async (h) => void (calls.del++, rows.delete(h)),
  };
  return { db, rows, calls };
}

test('each assistant keeps its own attachments', () => {
  const s = attachmentStore(null);
  const a = file('a.pdf');
  const p = file('p.png', 'image/png');
  s.save('amin', held([], [a]));
  s.save('bmw', held([p]));
  assert.deepEqual(s.load('amin'), held([], [a]));
  assert.deepEqual(s.load('bmw'), held([p]));
});

test('no attachments reads as empty', () => {
  assert.deepEqual(attachmentStore(null).load('mondrio'), held());
});

test('clearing one assistant (after a send) leaves the others', () => {
  const { db, rows, calls } = fakeDb();
  const s = attachmentStore(db);
  s.save('amin', held([], [file('a.pdf')]));
  s.save('bmw', held([], [file('b.pdf')]));
  s.save('amin', held());
  assert.deepEqual(s.load('amin'), held());
  assert.equal(s.load('bmw').docs.length, 1);
  assert.equal(rows.has('amin'), false);
  assert.equal(rows.has('bmw'), true);
  assert.equal(calls.del, 1);
});

test('load hands out a copy, not the stored arrays', () => {
  const s = attachmentStore(null);
  s.save('amin', held([], [file('a.pdf')]));
  s.load('amin').docs.length = 0;
  assert.equal(s.load('amin').docs.length, 1);
});

test('attachments survive a reload', async () => {
  const { db } = fakeDb();
  const a = file('a.pdf');
  const p = file('p.png', 'image/png');
  const before = attachmentStore(db);
  before.save('amin', held([p], [a]));
  before.save('bmw', held([], [file('b.pdf')]));

  const after = attachmentStore(db);
  assert.deepEqual(after.load('amin'), held(), 'nothing until the read finishes');
  await after.hydrate();
  assert.deepEqual(after.load('amin'), held([p], [a]));
  assert.equal(after.load('bmw').docs[0].name, 'b.pdf');
  assert.deepEqual(after.load('other'), held());
});

test('a save made while the read is running wins over the old copy', async () => {
  const { db } = fakeDb();
  attachmentStore(db).save('amin', held([], [file('old.pdf')]));

  const s = attachmentStore(db);
  const loading = s.hydrate();
  s.save('amin', held([], [file('new.pdf')]));
  await loading;
  assert.deepEqual(s.load('amin').docs.map((f) => f.name), ['new.pdf']);
});

test('an empty save at start-up does not wipe stored files', async () => {
  const { db, rows } = fakeDb();
  attachmentStore(db).save('amin', held([], [file('a.pdf')]));

  const s = attachmentStore(db);
  const loading = s.hydrate();
  s.save('amin', held());
  await loading;
  assert.equal(rows.has('amin'), true);
  assert.equal(s.load('amin').docs.length, 1);
});

test('saving the same files again does not rewrite the db', () => {
  const { db, calls } = fakeDb();
  const s = attachmentStore(db);
  const a = file('a.pdf');
  s.save('amin', held([], [a]));
  s.save('amin', held([], [a]));
  assert.equal(calls.put, 1);
  s.save('amin', held([], [a, file('b.pdf')]));
  assert.equal(calls.put, 2);
});

test('storage errors are swallowed and memory still works', async () => {
  const boom = async () => {
    throw new Error('blocked');
  };
  const s = attachmentStore({ all: boom, put: boom, del: boom });
  await assert.doesNotReject(s.hydrate());
  const a = file('a.pdf');
  assert.doesNotThrow(() => s.save('amin', held([], [a])));
  assert.deepEqual(s.load('amin'), held([], [a]));
  assert.doesNotThrow(() => s.save('amin', held()));
  assert.deepEqual(s.load('amin'), held());
  await new Promise((r) => setTimeout(r, 0)); // rejected puts must not surface as unhandled rejections
});
