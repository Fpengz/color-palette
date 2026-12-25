import test from "node:test";
import assert from "node:assert/strict";
import { IDBFactory } from "fake-indexeddb";
import { historyController, openConversations } from "../../frontend/src/storage/conversations.mjs";

function page() {
  const state = { data: null, warnings: 0 };
  const controls = historyController({
    snapshot: () => state.data,
    restore: data => { state.data = data; },
    stop: () => false,
    takeDrafts: () => [],
    render: (entries, active) => Object.assign(state, { entries, active }),
    warn: () => state.warnings++,
    fallback: () => "New chat",
  });
  return { state, ...controls };
}

function session(text) {
  return { log: [{ kind: "message", text, operator: true }], draft: "", attached: {} };
}

test("switch, reload, rename and delete preserve independent chat data and blobs", async () => {
  globalThis.indexedDB = new IDBFactory();
  const first = page();
  await first.init();
  first.state.data = session("Cup\nimage");
  first.state.data.log.push({ kind: "card", file: new Blob(["original"]) });
  first.state.data.attached = { viewer: { target: "#ABCDEF" } };
  first.changed(true);
  const id = first.state.active;
  assert.equal(first.state.entries[0].title, "Cup image");
  await first.select(null);
  first.state.data = session("Trial");
  first.state.data.paused = { remaining: ["compare", "trialStep"] };
  first.changed();
  await first.select(id);
  assert.equal(first.state.data.attached.viewer.target, "#ABCDEF");
  assert.equal(await first.state.data.log[1].file.text(), "original");
  await first.rename(id, "Reference");
  const reload = page();
  await reload.init();
  assert.equal(reload.state.active, id);
  assert.equal(reload.state.entries.find(entry => entry.id === id).title, "Reference");
  assert.equal(await reload.state.data.log[1].file.text(), "original");
  await reload.remove(id);
  const db = await openConversations();
  assert.equal(await db.load(id), undefined);
  assert.equal(reload.state.entries.length, 1);
  await reload.select(reload.state.entries[0].id);
  assert.deepEqual(reload.state.data.paused.remaining, ["compare", "trialStep"]);
  assert.equal(reload.state.warnings, 0);
});

test("blank chats stay out of the sidebar and drafts acquire the first sent title", async () => {
  globalThis.indexedDB = new IDBFactory();
  const app = page();
  await app.init();
  app.state.data = { log: [], draft: "", attached: {} };
  app.changed(true);
  assert.equal(app.state.entries.length, 0);
  app.state.data.draft = "draft";
  app.changed(true);
  app.state.data = session("New palette");
  app.changed(true);
  assert.equal(app.state.entries.length, 1);
  assert.equal(app.state.entries[0].title, "New palette");
});

test("disabled storage warns and retains chats in memory while switching", async () => {
  globalThis.indexedDB = undefined;
  const app = page();
  await app.init();
  app.state.data = session("Local");
  app.changed(true);
  const id = app.state.active;
  await app.select(null);
  await app.select(id);
  assert.equal(app.state.data.log[0].text, "Local");
  assert.ok(app.state.warnings > 0);
});

test("recall resolves confirmed trials across reload, rename and deletion", async () => {
  globalThis.indexedDB = new IDBFactory();
  const app = page();
  await app.init();
  const readings = { target: [60, 0, 2], measured: [57, 1, 4] };
  app.state.data = session("Blue sample");
  app.state.data.log.push({ kind: "card", key: "compare", text: "ΔE00 3", readings });
  await app.changed(true);
  const id = app.state.active;
  await app.select(null);
  const reload = page();
  await reload.init();
  const trials = [{ conversationId: id, id: "trial", ...readings, text: "ABS temperature" }];
  const [hit] = await reload.search("previous ABS trial", {}, trials);
  assert.equal(hit.items[0].confirmed, true);
  assert.equal(hit.items[0].position, 1);
  assert.equal((await reload.search("Lab 61 0 2"))[0].id, id);
  assert.deepEqual(await reload.search("Lab 80 0 2"), []);
  await reload.rename(id, "New title");
  assert.equal((await reload.resolve(hit, trials)).title, "New title");
  assert.equal(await reload.resolve(hit, []), undefined);
  assert.equal(reload.state.active, null);
  await reload.remove(id);
  assert.equal(await reload.resolve(hit, trials), undefined);
  assert.deepEqual(await reload.search("previous ABS trial", {}, trials), []);
});

test("visual search indexes legacy photos once and deletes vectors with their source", async () => {
  globalThis.indexedDB = new IDBFactory();
  const app = page();
  await app.init();
  app.state.data = session("Cup");
  app.state.data.log.push({ kind: "card", key: "extractedPalette", file: new Blob(["cup"]) });
  await app.changed(true);
  const id = app.state.active;
  const query = { version: "demo", vector: [1, 0] };
  let calls = 0;
  const encode = async () => { calls++; return query; };
  const signal = new AbortController().signal;
  assert.equal((await app.similar(query, encode, signal)).matches.length, 0);
  await app.select(null);
  assert.equal((await app.similar(query, encode, signal)).matches[0].id, id);
  const reload = page();
  await reload.init();
  assert.equal((await reload.similar(query, encode, signal)).matches[0].position, 1);
  assert.equal(calls, 1);
  await assert.rejects(reload.similar(query, encode, AbortSignal.abort()), { name: "AbortError" });
  await reload.remove(id);
  assert.equal(await (await openConversations()).vectors(id), undefined);
});

test("search after a reload reads the saved text index, not the chats", async () => {
  globalThis.indexedDB = new IDBFactory();
  const first = page();
  await first.init();
  first.state.data = session("Teal crate for the harbor");
  first.state.data.log.push({ kind: "card", key: "formula", text: "5 kg", colors: [["#0C5A5C", "Target"]] });
  await first.changed(true);
  const id = first.state.active;
  // Replace the stored chat, so a result can only come from the index saved beside it.
  await new Promise(done => {
    const open = indexedDB.open("chromix-conversations", 1);
    open.onsuccess = () => {
      const tx = open.result.transaction("sessions", "readwrite");
      tx.objectStore("sessions").put(session("Something else"), id);
      tx.oncomplete = () => { open.result.close(); done(); };
    };
  });
  const reload = page();
  await reload.init();
  await reload.select(null);
  const [match] = await reload.search("find the harbor recipe");
  assert.equal(match.id, id);
  await reload.remove(id);
  const db = await openConversations();
  assert.equal(await db.recall(id), undefined);
});
