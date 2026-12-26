import test from "node:test";
import assert from "node:assert/strict";
import { runWorkspace, sendToRun, stepFor, streamRun } from "../../frontend/src/features/assistant/agent-run.mjs";

async function collect(chunks, status = 200) {
  const events = [];
  const body = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
  globalThis.fetch = async () => new Response(body, { status });
  await streamRun({}, { headers: {}, signal: new AbortController().signal, onEvent: event => events.push(event) });
  return events;
}
const bytes = text => new TextEncoder().encode(text);

test("events survive being split anywhere, even inside a character", async () => {
  const text = '{"type":"text","text":"色差 0.07"}\n{"type":"done"}\n';
  const all = bytes(text);
  for (let cut = 1; cut < all.length; cut++) {
    assert.deepEqual(await collect([all.slice(0, cut), all.slice(cut)]),
      [{ type: "text", text: "色差 0.07" }, { type: "done" }]);
  }
});

test("errors and early endings keep a code the screen can translate", async () => {
  await assert.rejects(collect([bytes('{"type":"error","code":"model_key"}\n')]), { code: "model_key" });
  await assert.rejects(collect([bytes('{"type":"text","text":"Hi"}\n')]), { code: "model_interrupted" });
  await assert.rejects(collect([bytes('{"detail":{"code":"model_config"}}')], 400), { code: "model_config" });
});

test("a message is refused when the run has ended or the server is gone", async () => {
  globalThis.fetch = async () => new Response("{}", { status: 409 });
  assert.equal(await sendToRun("a", "Hi"), false);
  globalThis.fetch = async () => { throw new TypeError(); };
  assert.equal(await sendToRun("a", "Hi"), false);
});

test("tool calls map to step names", () => {
  assert.equal(stepFor({ name: "check_recipe", arguments: {} }), "compare");
  assert.equal(stepFor({ name: "show", arguments: { item: "palette" } }), "viewer");
  assert.equal(stepFor({ name: "ask_user", arguments: {} }), undefined);
});

test("the workspace keeps exact values and works for older saved chats", () => {
  const { recipe, palette, batch_kg } = runWorkspace({
    viewer: { palette: [["#EE4C3A", "18.4%"]] }, inventory: [], batch: 0,
    formula: { target: "#EE4C3A", predicted: "#ED4C3A", delta: 0.4, estimate_kg: [["Resin", 3], ["Red", 1]] },
  });
  assert.deepEqual(palette.colors, [{ hex: "#EE4C3A", share: 18.4 }]);
  assert.equal(recipe.batch_kg, 4);
  assert.deepEqual(recipe.ingredients.map(item => item.percentage), [75, 25]);
  assert.equal(batch_kg, undefined);
});

test("the workspace sends a minimum resin share only when it is one", () => {
  const share = resinShare => runWorkspace({ inventory: [], batch: 1, resinShare }).minimum_resin_percent;
  assert.equal(share(85), 85);
  assert.equal(share(0), 0);
  // The server then keeps its own default instead of rejecting the whole run.
  assert.equal(share(NaN), undefined);
  assert.equal(share(150), undefined);
});
