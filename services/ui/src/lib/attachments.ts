/** Unsent composer attachments, one set per assistant. Kept in memory and, when the browser allows, in IndexedDB so a reload keeps them. */
export interface Held {
  photos: File[];
  docs: File[];
}

/** Where the files live between reloads. */
export interface Db {
  all(): Promise<[string, Held][]>;
  put(host: string, held: Held): Promise<void>;
  del(host: string): Promise<void>;
}

const empty = (): Held => ({ photos: [], docs: [] });
const isEmpty = (h: Held) => !h.photos.length && !h.docs.length;
const same = (a: File[], b: File[]) => a.length === b.length && a.every((f, i) => f === b[i]);

export function attachmentStore(db: Db | null) {
  const mem = new Map<string, Held>();
  let hydrated = !db;

  return {
    /** Reads what an earlier visit left; anything saved since this store started wins. */
    async hydrate() {
      if (hydrated || !db) return;
      try {
        for (const [host, held] of await db.all()) if (!mem.has(host)) mem.set(host, held);
      } catch {
        /* storage blocked */
      }
      hydrated = true;
    },
    load(host: string): Held {
      const h = mem.get(host);
      return h ? { photos: [...h.photos], docs: [...h.docs] } : empty();
    },
    /** Empty drops the entry (after a send). An empty save with nothing held is a no-op, so a start-up save cannot wipe what is still being read. */
    save(host: string, held: Held) {
      const prev = mem.get(host);
      if (!prev && isEmpty(held)) return;
      if (prev && same(prev.photos, held.photos) && same(prev.docs, held.docs)) return;
      if (isEmpty(held)) {
        mem.delete(host);
        db?.del(host).catch(() => {});
        return;
      }
      const copy = { photos: [...held.photos], docs: [...held.docs] };
      mem.set(host, copy);
      db?.put(host, copy).catch(() => {});
    },
  };
}

/** IndexedDB behind the Db interface; null where it is missing (private mode, old browsers). */
export function indexedDb(): Db | null {
  if (typeof indexedDB === 'undefined') return null;
  let opened: Promise<IDBDatabase> | undefined;
  const open = () =>
    (opened ??= new Promise<IDBDatabase>((resolve, reject) => {
      const r = indexedDB.open('agent-hub', 1);
      r.onupgradeneeded = () => r.result.createObjectStore('attachments');
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => reject(r.error);
    }));
  const run = async (mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest[]) => {
    const tx = (await open()).transaction('attachments', mode);
    const reqs = fn(tx.objectStore('attachments'));
    return new Promise<unknown[]>((resolve, reject) => {
      tx.oncomplete = () => resolve(reqs.map((r) => r.result));
      tx.onerror = tx.onabort = () => reject(tx.error);
    });
  };
  return {
    async all() {
      const [keys, vals] = (await run('readonly', (s) => [s.getAllKeys(), s.getAll()])) as [string[], Held[]];
      return keys.map((k, i): [string, Held] => [k, vals[i]]);
    },
    async put(host, held) {
      await run('readwrite', (s) => [s.put(held, host)]);
    },
    async del(host) {
      await run('readwrite', (s) => [s.delete(host)]);
    },
  };
}

/** The app's one store, so a Composer that remounts still sees what was held. */
export const attachments = attachmentStore(indexedDb());
