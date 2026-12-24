import test from "node:test";
import assert from "node:assert/strict";
import { indexConversation, searchContext, modelWorkspace, references } from "../../frontend/src/features/workspace/recall.mjs";

const entries = indexConversation({
  draft: "private draft", key: "secret",
  log: [
    { kind: "message", operator: true, text: "Mix for coral-cup.png" },
    { kind: "card", key: "extractedPalette", file: { name: "coral-cup.png", data: "private pixels" },
      colors: [["#DA4433", "80%"], ["#C0C0C0", "20%"]] },
    { kind: "card", key: "formula", colors: [["#DA4433", "Target"]], text: "5 kg",
      recipe: { rows: [{ name: "Ochre", mass_kg: 0.3 }] } },
    { kind: "sources", refs: [] },
    { kind: "message", text: "private cited response" },
    { kind: "card", key: "memory", text: "private notes" },
  ],
});
const chats = [{ id: "cup", title: "珊瑚杯", updated: 1, entries }];

test("recall searches multilingual titles, image names, ingredients and swatches", () => {
  for (const query of ["Find my coral-cup.png recipe", "上次珊瑚杯的配方", "previous recipe using ochre"]) {
    const [hit] = searchContext(chats, query);
    assert.equal(hit.items[0].type, "formula");
    assert.equal(hit.items[1].image, true);
    assert.match(hit.items[0].text, /Ochre 0.3 kg/);
  }
  assert.equal(searchContext(chats, "上次的色板")[0].items[0].position, 1);
  assert.equal(searchContext(chats, "new.png", { colors: ["#DA4434"] })[0].id, "cup");
  assert.equal(searchContext(chats, "What about #DA4434?")[0].id, "cup");
  assert.doesNotMatch(JSON.stringify(entries), /private|secret/);
});

test("search excludes the active chat, unrelated evidence and false trial matches", () => {
  assert.deepEqual(searchContext(chats, "last palette", { exclude: "cup" }), []);
  for (const query of ["Recall my last trial", "previous indigo palette", "Mix #142AAA", "make a recipe"]) {
    assert.deepEqual(searchContext(chats, query), []);
  }
  const digital = indexConversation({ log: [
    { kind: "card", key: "compare", colors: [["#C00000"]], text: "ΔE00 1.2" },
  ] });
  assert.deepEqual(searchContext([{ entries: digital }], "last trial"), []);
});

test("only bounded excerpts go to approved models and links contain no copied evidence", () => {
  const matches = searchContext(chats, "previous recipe");
  const current = { target: "#BADA55" };
  assert.deepEqual(JSON.parse(modelWorkspace(current, matches, "openrouter", false)), current);
  for (const [provider, share] of [["ollama", false], ["lmstudio", false], ["qwen", true]]) {
    const workspace = modelWorkspace(current, Array(20).fill(matches[0]), provider, share);
    assert.ok(workspace.length <= 3000);
    assert.match(workspace, /Ochre/);
    assert.equal(JSON.parse(workspace).target, current.target);
    assert.doesNotMatch(workspace, /secret|private/);
  }
  assert.doesNotMatch(JSON.stringify(references(matches)), /Ochre|png|DA4433/);
});
