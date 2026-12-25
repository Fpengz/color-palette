import assert from "node:assert/strict";
import test from "node:test";
import { cleanShop, mayAsk, nextFact, shopFacts } from "../../frontend/src/features/assistant/shop.mjs";

test("asks for one missing fact at a time and respects a skip", () => {
  assert.equal(nextFact({}, []), "resin");
  assert.equal(nextFact({ resin: "PP" }, ["process"]), "light");
  assert.equal(nextFact(Object.fromEntries(shopFacts.map(item => [item, "x"])), []), undefined);
});

test("keeps only known facts with text, within the size the server accepts", () => {
  assert.deepEqual(cleanShop({ resin: " PP ", light: "  ", tolerance: 3, other: "x" }), { resin: "PP" });
  assert.equal(cleanShop({ resin: "x".repeat(200) }).resin.length, 80);
  assert.deepEqual(cleanShop(null), {});
});

test("asks only below a finished result and never on top of another question", () => {
  const done = { kind: "step", state: "stepDone" };
  assert.equal(mayAsk([done, { kind: "card" }]), true);
  assert.equal(mayAsk([done, { kind: "message", text: "It is a little too dark." }]), true);
  assert.equal(mayAsk([done, { kind: "message", text: "要配多少公斤？" }]), false);
  assert.equal(mayAsk([{ kind: "message", text: "Please send both readings." }]), false);
  assert.equal(mayAsk([{ kind: "step", state: "stepFailed" }]), false);
});
