import test from "node:test";
import assert from "node:assert/strict";
import { ingredientShares, product, productEvidence, productRequest, rankProducts, similarity } from "../../frontend/src/features/workspace/products.mjs";

const embedding = (x, y) => ({ vector: [x, y], version: "v1" });

test("visual retrieval ranks vectors across chats and excludes incompatible embeddings", () => {
  const query = embedding(3, 0);
  const rows = [
    { id: "a", position: 1, embedding: embedding(4, 3) },
    { id: "b", position: 2, embedding: embedding(2, 0) },
    { id: "b", position: 4, embedding: embedding(3, 1) },
    { id: "c", position: 5, embedding: embedding(0, 1) },
  ];
  assert.deepEqual(rankProducts(query, rows), [
    { id: "b", position: 2, score: 1 }, { id: "a", position: 1, score: 0.8 },
  ]);
  assert.equal(similarity(query, { ...query, version: "old" }), 0);
  assert.equal(similarity(query, embedding(0, 0)), 0);
  assert.equal(similarity(query, { version: "v1", vector: [1] }), 0);
});

test("comparisons stay within one upload and separate measurements from simulations", () => {
  const image = { file: {}, colors: [["#ABCDEF", "100%"]] };
  const recipe = { colors: [["#abcdef"]], recipe: { rows: [
    { name: "Resin", mass_kg: 4 }, { name: "Red", mass_kg: 1 },
  ] } };
  const log = [image, recipe, { key: "compare", colors: [["#ABCDEF"]], text: "simulation" },
    image, { key: "compare", text: "readings" }];
  const trials = [{ conversationId: "a", imagePosition: 3, text: "Confirmed note" }];
  const first = product(log, 0, trials, "a");
  assert.equal(first.trial, undefined);
  assert.equal(ingredientShares(first.recipe).get("Resin"), 80);
  const second = product(log, 3, trials, "a");
  assert.equal(second.trial, "Confirmed note");
  assert.equal(second.recipe, undefined);
  assert.equal(product(log, 3, trials, "b").trial, "readings");
});

test("English and Chinese visual lookup requests remain distinct from ordinary lab questions", () => {
  assert.ok(productRequest("Find similar products and compare recipes"));
  assert.ok(productRequest("帮我找以前相似的产品，对比色板和配方"));
  assert.equal(productRequest("Compare my previous Lab trial"), false);
  assert.equal(productRequest("Recall my last image"), false);
});

test("follow-ups use matched evidence without uploading images or vectors", () => {
  const image = {
    file: { name: "cup.png", data: "private-pixels" }, colors: [["#ABCDEF", "100%"]],
    vision: { vector: [1, 0], caption: "blue cup" },
  };
  const recipe = { colors: [["#ABCDEF"]], recipe: {
    summary: "2 kg", rows: [{ name: "Resin", mass_kg: 2 }],
  } };
  const items = productEvidence({ image, recipe, trial: "Lab result", confirmed: true }, 0.91);
  assert.match(items[0].text, /blue cup/);
  assert.match(items[1].text, /Resin 100.00%/);
  assert.equal(items[2].confirmed, true);
  assert.doesNotMatch(JSON.stringify(items), /private-pixels|vector/);
});
