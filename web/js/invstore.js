// Storage for INVESTIGATIONS (investigations.js): each investigation, its traces and their
// pictures, kept in this browser's IndexedDB. Pictures are too large for localStorage, which holds
// only the id of the investigation last open and the byline last used.
//
//   inv     { id, title, question, conclusions, handle, logo, order: [trace id...], created, updated }
//   traces  { id, inv, kind, title, detail, text, w, h, thumb, added }
//   blobs   { id, inv, blob }          the trace's full-size picture, under the trace's id
//
// `order` lists the traces placed on the line of inquiry, first to last; a trace not in it waits
// in the tray. Pictures sit apart from the traces so that saving a note rewrites a few kilobytes,
// not the picture: a small write started as the page closes still lands. If IndexedDB is not
// available (some private windows), everything is held in memory for the session and
// `persistent()` says so.

const DB = 'cheyenne-investigations';
const ACTIVE = 'cheyenne.inv.active', BYLINE = 'cheyenne.inv.byline';

let dbp = null;
let db = null;                     // the open database, once `dbp` has settled
let ready = false;
let mem = null;                    // { inv, traces, blobs: Map } when IndexedDB cannot be used

function upgrade(req, from) {
  const d = req.result;
  if (from < 1) {
    d.createObjectStore('inv', { keyPath: 'id' });
    d.createObjectStore('traces', { keyPath: 'id' }).createIndex('inv', 'inv');
  }
  if (from < 2) {
    const blobs = d.createObjectStore('blobs', { keyPath: 'id' });
    blobs.createIndex('inv', 'inv');
    if (from === 1) {              // version 1 kept each picture inside its trace
      req.transaction.objectStore('traces').openCursor().onsuccess = (e) => {
        const c = e.target.result;
        if (!c) return;
        const { blob, ...rest } = c.value;
        if (blob) { blobs.put({ id: rest.id, inv: rest.inv, blob }); c.update(rest); }
        c.continue();
      };
    }
  }
}

function open() {
  if (!dbp) {
    dbp = new Promise((resolve) => {
      const done = (d) => { db = d; ready = true; if (!d) mem = { inv: new Map(), traces: new Map(), blobs: new Map() }; resolve(d); };
      try {
        const req = indexedDB.open(DB, 2);
        req.onupgradeneeded = (e) => upgrade(req, e.oldVersion);
        req.onsuccess = () => done(req.result);
        req.onerror = req.onblocked = () => done(null);
      } catch { done(null); }
    });
  }
  return dbp;
}

function run(names, mode, fn) {
  if (!db) return Promise.resolve(fn(null));
  return new Promise((resolve, reject) => {
    const t = db.transaction(names, mode === 'readonly' ? 'readonly' : 'readwrite');
    const req = fn((name) => t.objectStore(name));
    // A write is committed at once, not after its answer comes back: the answer never reaches a
    // page that is closing, and the write would be dropped. `write` is for plain puts and deletes;
    // a transaction that walks a cursor has more requests to make and commits by itself.
    if (mode === 'write' && t.commit) t.commit();
    t.oncomplete = () => resolve(req && req.result);
    t.onerror = t.onabort = () => reject(t.error || new Error('storage failed'));
  });
}

/**
 * Runs `fn(s)` in one transaction over the named stores, where `s(name)` is a store (`s` is null
 * when held in memory), and resolves with the returned request's result once it has committed.
 * `mode` is 'readonly', 'write' (plain puts and deletes) or 'readwrite' (anything that reads as it
 * writes). With the database already open the requests are made before this returns, so several
 * saves started together, as when the page is closing, are all on their way at once.
 */
const tx = (names, mode, fn) => (ready ? run(names, mode, fn) : open().then(() => run(names, mode, fn)));

/** Deletes every record of `name` that belongs to investigation `inv`. */
function wipe(store, inv) {
  store.index('inv').openKeyCursor(IDBKeyRange.only(inv)).onsuccess = (e) => {
    const c = e.target.result;
    if (c) { store.delete(c.primaryKey); c.continue(); }
  };
}

/** False when nothing will outlive this page. */
export const persistent = async () => !!(await open());

export const uid = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;

export async function listInvestigations() {
  const all = (await tx('inv', 'readonly', (s) => (s ? s('inv').getAll() : [...mem.inv.values()]))) || [];
  return all.sort((a, b) => b.updated - a.updated);
}

export const getInvestigation = (id) => tx('inv', 'readonly', (s) => (s ? s('inv').get(id) : mem.inv.get(id)));

export function putInvestigation(inv) {
  inv.updated = Date.now();
  return tx('inv', 'write', (s) => (s ? s('inv').put(inv) : void mem.inv.set(inv.id, inv)));
}

/** The traces of an investigation, without their pictures (see `pictureOf`). */
export const tracesOf = async (inv) => (await tx('traces', 'readonly', (s) => (s ? s('traces').index('inv').getAll(inv) : [...mem.traces.values()].filter((t) => t.inv === inv)))) || [];

/** Keeps a new trace and its full-size picture, together or not at all. */
export const addTrace = (t, blob) => tx(['traces', 'blobs'], 'write', (s) => {
  const rec = { id: t.id, inv: t.inv, blob };
  if (!s) { mem.traces.set(t.id, t); mem.blobs.set(t.id, rec); return undefined; }
  s('blobs').put(rec);
  return s('traces').put(t);
});

/** Saves a trace's title and note. */
export const putTrace = (t) => tx('traces', 'write', (s) => (s ? s('traces').put(t) : void mem.traces.set(t.id, t)));

/** A trace's full-size picture, or undefined if it has gone. */
export const pictureOf = async (id) => (await tx('blobs', 'readonly', (s) => (s ? s('blobs').get(id) : mem.blobs.get(id))) || {}).blob;

export const deleteTrace = (id) => tx(['traces', 'blobs'], 'write', (s) => {
  if (!s) { mem.traces.delete(id); mem.blobs.delete(id); return undefined; }
  s('blobs').delete(id);
  return s('traces').delete(id);
});

export const deleteInvestigation = (id) => tx(['inv', 'traces', 'blobs'], 'readwrite', (s) => {
  if (!s) {
    for (const m of [mem.traces, mem.blobs]) for (const [k, v] of m) if (v.inv === id) m.delete(k);
    mem.inv.delete(id);
    return undefined;
  }
  wipe(s('traces'), id);
  wipe(s('blobs'), id);
  return s('inv').delete(id);
});

const read = (key) => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };
const write = (key, v) => { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* storage full or off: not kept */ } };

export const activeId = () => read(ACTIVE);
export const setActiveId = (id) => write(ACTIVE, id);
/** The handle and picture last used, offered to the next new investigation. */
export const lastByline = () => read(BYLINE) || { handle: '', logo: '' };
export const setLastByline = (handle, logo) => write(BYLINE, { handle, logo });
