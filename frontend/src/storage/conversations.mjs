import { rankProducts } from "../features/workspace/products.mjs";
import { indexConversation, sameReading, searchContext } from "../features/workspace/recall.mjs";

// Raise this when indexConversation returns something different, so saved indexes are rebuilt.
const RECALL_VERSION = 1;

export function openConversations() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("chromix-conversations", 1);
    request.onupgradeneeded = () => {
      for (const name of ["index", "sessions", "preferences"]) request.result.createObjectStore(name);
    };
    request.onerror = request.onblocked = () => reject(new Error("History unavailable"));
    request.onsuccess = () => {
      const db = request.result;
      db.onversionchange = () => db.close();
      function transact(stores, mode, work) {
        return new Promise((done, fail) => {
          const tx = db.transaction(stores, mode);
          const result = work(name => tx.objectStore(name));
          tx.oncomplete = () => done(result?.result);
          tx.onabort = () => fail(tx.error);
        });
      }
      resolve({
        list: () => transact(["index"], "readonly", store => store("index").getAll()),
        vectors: id => transact(["preferences"], "readonly", store => store("preferences").get("visual:" + id)),
        indexImages: (id, vectors) => transact(["preferences"], "readwrite", store =>
          store("preferences").put(vectors, "visual:" + id)),
        recall: id => transact(["preferences"], "readonly", store => store("preferences").get("recall:" + id)),
        indexText: (id, updated, entries) => transact(["preferences"], "readwrite", store =>
          store("preferences").put({ version: RECALL_VERSION, updated, entries }, "recall:" + id)),
        active: () => transact(["preferences"], "readonly", store => store("preferences").get("active")),
        select: id => transact(["preferences"], "readwrite", store => store("preferences").put(id, "active")),
        load: id => transact(["sessions"], "readonly", store => store("sessions").get(id)),
        save: (entry, data, entries) => transact(["index", "sessions", "preferences"], "readwrite", store => {
          store("preferences").put({ version: RECALL_VERSION, updated: entry.updated, entries }, "recall:" + entry.id);
          store("index").put(entry, entry.id);
          store("sessions").put(data, entry.id);
          store("preferences").put(entry.id, "active");
        }),
        rename: entry => transact(["index"], "readwrite", store => store("index").put(entry, entry.id)),
        remove: id => transact(["index", "sessions", "preferences"], "readwrite", store => {
          store("preferences").delete("visual:" + id);
          store("preferences").delete("recall:" + id);
          store("index").delete(id);
          store("sessions").delete(id);
        }),
      });
    };
  });
}

function conversationTitle(snapshot, fallback) {
  const first = snapshot.log.find(row => row.kind === "message" && row.operator);
  const title = first?.text || snapshot.draft || fallback;
  return title.replace(/\s+/g, " ").trim().slice(0, 90);
}

export function historyController({ snapshot, restore, takeDrafts, stop, render, warn, fallback }) {
  const index = new Map();
  const temporary = new Map();
  const cache = new Map();
  let db;
  let active = null;
  let ready = false;
  let switching = false;
  let dirty = false;
  let timer;
  let kept = false;
  const draftPanels = new Map();

  function refresh() {
    render([...index.values()].sort((a, b) => b.updated - a.updated), active);
  }

  function save() {
    clearTimeout(timer);
    if (!ready || !dirty) return;
    const data = snapshot();
    if (!active && !data.log.length && !data.draft.trim() && !Object.keys(data.attached).length && !data.readings) return;
    dirty = false;
    active ??= crypto.randomUUID();
    const existing = index.get(active);
    const started = data.log.some(row => row.kind === "message" && row.operator);
    const entry = {
      id: active, updated: Date.now(),
      title: existing?.fixed ? existing.title : conversationTitle(data, fallback()),
      fixed: existing?.fixed || started,
      hasImage: data.log.some(event => event.file),
    };
    index.set(active, entry);
    const entries = indexConversation(data);
    cache.set(active, entries);
    refresh();
    const persist = db?.save(entry, data, entries);
    // Ask once for storage the browser will not clear by itself when the disk fills up.
    if (!kept) {
      kept = true;
      globalThis.navigator?.storage?.persist?.().catch(() => {});
    }
    const keep = () => {
      if (index.get(entry.id) !== entry) return;
      temporary.set(entry.id, structuredClone(data));
      warn();
    };
    if (persist) persist.then(() => temporary.delete(entry.id), keep);
    else keep();
    return persist?.catch(() => {});
  }

  function changed(immediate = false) {
    if (!ready || switching) return;
    dirty = true;
    clearTimeout(timer);
    if (immediate) return save();
    else timer = setTimeout(save, 350);
  }

  async function select(id) {
    if (!ready || switching || (id && id === active)) return;
    switching = true;
    try {
      if (stop()) dirty = true;
      await save();
      const data = id && (temporary.get(id) || await db?.load(id));
      if (id && !data) throw new Error("Missing conversation");
      if (db) await db.select(id).catch(warn);
      if (active) draftPanels.set(active, takeDrafts());
      restore(data || null, draftPanels.get(id));
      draftPanels.delete(id);
      active = id;
      dirty = false;
      refresh();

    } catch {
      warn();
    } finally {
      switching = false;
    }
  }

  async function load(id) {
    if (index.has(id)) return temporary.get(id) || db?.load(id);
  }

  // Search needs only text and color values, so read those instead of the whole chat with its photos.
  async function evidence(id, trials) {
    if (!cache.has(id)) {
      const saved = temporary.has(id) ? undefined : await db?.recall(id);
      const { updated } = index.get(id) || {};
      if (saved?.version === RECALL_VERSION && saved.updated === updated) {
        if (!cache.has(id)) cache.set(id, saved.entries);
      } else {
        const data = await load(id);
        if (!data || !index.has(id)) return [];
        if (!cache.has(id)) {
          cache.set(id, indexConversation(data));
          await db?.indexText(id, updated, cache.get(id)).catch(() => {});
        }
      }
    }
    // Legacy trials lack chat IDs. Only link an unambiguous measurement pair.
    if (trials.some(row => !row.conversationId) && cache.size !== index.size) {
      for (const other of index.keys()) if (!cache.has(other)) await evidence(other, []);
    }
    const entries = cache.get(id) || [];
    const confirmed = trials.filter(row => {
      if (row.conversationId) return row.conversationId === id;
      if (!entries.some(entry => sameReading(entry, row))) return false;
      return cache.size === index.size && ![...cache].some(([other, values]) =>
        other !== id && values.some(entry => sameReading(entry, row)));
    }).map(row => {
      const source = entries.findLast(entry => sameReading(entry, row));
      return {
        type: "compare", confirmed: true, trialId: row.id, position: source?.position ?? -1,
        lab: row.target, prompt: source?.prompt, text: row.text,
      };
    });
    return [...entries, ...confirmed];
  }

  return {
    changed, select, refresh, load,
    get activeId() { return active; },
    entry: id => index.get(id),
    async similar(query, encode, signal) {
      const candidates = [];
      let skipped = 0;
      for (const { id, hasImage, updated } of index.values()) {
        signal.throwIfAborted();
        if (!hasImage || id === active) continue;
        try {
          const saved = await db?.vectors(id);
          const vectors = saved?.version === query.version ? saved.items : {};
          if (saved?.version !== query.version || saved.updated !== updated) {
            const data = await load(id);
            if (!data) continue;
            // Log rows are append-only. Reuse existing positions as the chat grows.
            for (const [position, row] of data.log.entries()) {
              if (!row.file || vectors[position]) continue;
              signal.throwIfAborted();
              const result = row.vision?.version === query.version ? row.vision : await encode(row.file, signal);
              vectors[position] = result.vector;
            }
            if (index.has(id)) {
              await db?.indexImages(id, { version: query.version, updated, items: vectors }).catch(warn);
            }
          }
          for (const [key, vector] of Object.entries(vectors)) {
            candidates.push({ id, position: Number(key), embedding: { version: query.version, vector } });
          }
        } catch {
          signal.throwIfAborted();
          skipped++;
        }
      }
      return { matches: rankProducts(query, candidates).filter(row => index.has(row.id)), skipped };
    },
    async resolve(ref, trials) {
      const entries = await evidence(ref.id, trials);
      const items = ref.items.map(({ position, trialId }) => entries.find(entry =>
        trialId ? entry.trialId === trialId : !entry.trialId && entry.position === position)).filter(Boolean);
      if (index.has(ref.id) && items.length) return { ...index.get(ref.id), items };
    },
    async search(text, context = {}, trials = []) {
      const chats = [];
      for (const id of index.keys()) {
        if (id === active || context.signal?.aborted) continue;
        try {
          const entries = await evidence(id, trials);
          if (index.has(id)) chats.push({ ...index.get(id), entries });
        } catch { warn(); }
      }
      return searchContext(chats, text, { ...context, exclude: active });
    },
    async init() {
      try {
        db = await openConversations();
        for (const entry of await db.list()) index.set(entry.id, entry);
        const last = await db.active();
        if (index.has(last)) {
          const data = await db.load(last);
          if (data) {
            restore(data);
            active = last;
          }
        }
      } catch {
        warn();
      } finally {
        ready = true;
        refresh();
      }
    },
    async rename(id, title) {
      const entry = { ...index.get(id), title, fixed: true };
      try {
        if (!temporary.has(id)) await db?.rename(entry);
        index.set(id, entry);
        refresh();
      } catch { warn(); }
    },
    async remove(id) {
      if (switching) return;
      switching = true;
      try {
        if (active === id) {
          clearTimeout(timer);
          stop();
        }
        await db?.remove(id);
        temporary.delete(id);
        draftPanels.delete(id);
        cache.delete(id);
        index.delete(id);
        if (active === id) {
          active = null;
          dirty = false;
          restore(null);
        }
        refresh();
      } catch { warn(); }
      finally { switching = false; }
    },
    flush: save,
  };
}
