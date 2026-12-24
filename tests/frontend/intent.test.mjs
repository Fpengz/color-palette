import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { isExplicit, parseRequest, planSteps, swatchIndex } from "../../frontend/src/features/assistant/intent.mjs";

test("extracts Lab values without counting metric digits", () => {
  const result = parseRequest("What is ΔE00 for (60, -2, 3) and (52.3, 0, 0)?");
  assert.equal(result.skill, "compare");
  assert.deepEqual(result.numbers, [60, -2, 3, 52.3, 0, 0]);
  assert.equal(parseRequest("比较 #FF00FF 和 #ffffff").skill, "compare");
  assert.equal(parseRequest("Plan a trial").plan, true);
});

test("binds quantities to the requested batch", () => {
  const result = parseRequest("配制 250 克 #CC0044");
  assert.equal(result.skill, "formula");
  assert.equal(result.kg, 0.25);
  assert.equal(parseRequest("Mix -5 kg").kg, -5);
  assert.equal(parseRequest("mix 10 kg or 5 kg").invalidMass, true);
  assert.equal(parseRequest("mix #123").invalidHex, true);
  assert.equal(parseRequest("Mix 3 lbs of #012345").invalidMass, true);
});

test("routes data and distinguishes explanatory questions", () => {
  assert.equal(parseRequest("Extract a palette").skill, "viewer");
  assert.equal(parseRequest("Can you get the most frequent hues from a photo?").skill, "viewer");
  assert.equal(parseRequest("查看记忆").skill, "memory");
  assert.equal(parseRequest("Analyze a spectrum").skill, "emission");
  assert.equal(parseRequest("plot these\n410,1\n420,2").csv, "410,1\n420,2");
  assert.equal(parseRequest("What is a palette?").skill, undefined);
});


test("image to formula to prediction check, with or without a file", () => {
  const text = "Extract the palette from my image and mix 5 kg of the second color, then compare";
  const expected = ["viewer", "formula", "compare"];
  assert.deepEqual(planSteps(text, parseRequest(text)), expected);
  assert.deepEqual(planSteps(text, parseRequest(text), "photo.png"), expected);
  assert.equal(swatchIndex(text), 1);
  assert.equal(swatchIndex("第一种颜色"), 0);
  assert.equal(swatchIndex("First extract the palette"), -1);
  const chinese = "从图片提取颜色，生成 5 kg 配方并比较色差";
  assert.deepEqual(planSteps(chinese, parseRequest(chinese)), expected);
});

test("planned steps use each tool once and include dependencies", () => {
  assert.deepEqual(planSteps("", parseRequest(""), "x.jpg"), ["viewer"]);
  const trial = "Compare Lab 60 0 2 vs 57.2 0.8 4.1 and plan a trial";
  assert.deepEqual(planSteps(trial, parseRequest(trial)), ["compare", "trialStep"]);
  assert.deepEqual(planSteps("", parseRequest(""), "reading.csv"), ["emission"]);
});

test("numbered swatches do not collide with hex colors or masses", () => {
  const text = "Make a 3 kg formula from swatch #2";
  assert.equal(swatchIndex(text), 1);
  assert.equal(parseRequest(text).invalidHex, false);
  assert.equal(swatchIndex("mix the dominant color 3 kg"), -1);
  assert.deepEqual(planSteps(text, parseRequest(text)), ["viewer", "formula"]);
});

test("requests run without the model only when every word is understood", () => {
  const explicit = text => isExplicit(text, parseRequest(text));
  for (const text of [
    "Mix 5 kg of #D8503F", "配制 5 公斤 #D8503F", "Could you mix 250 g of #0C5A5C for me?", "Plan a trial",
    "Compare #D8503F and #D0362B", "Compare Lab 60, 0, 2 vs 57.2, 0.8, 4.1", "提取色板", "查看记忆",
    "Extract a palette from this image, mix 5 kg of the second color and compare the predicted color with the target.",
  ]) assert.ok(explicit(text), text);
  for (const text of [
    "Give me 1 kg of the blue one", "1 kg each of #D8503F and #214E9C", "Mix 2 kg of #D8503F and #214E9C",
    "Mix 3 lb of #D8503F", "Mix 5 kg of #D8503F without carbon black", "Mix #D850",
    "Compare sample 50.8, -0.2, 0.3 with target 52.1, -0.4, -1.2", "配 5 公斤 #D8503F，不要用炭黑",
  ]) assert.ok(!explicit(text), text);
});

test("instant answers agree with the assistant's test set", () => {
  const { cases } = JSON.parse(readFileSync(new URL("../../evals/cases.json", import.meta.url)));
  const steps = { mix_recipe: "formula", compare_colors: "compare", check_recipe: "compare", plan_trial: "trialStep" };
  let checked = 0;
  for (const { id, ask, calls = [], waits } of cases) {
    const request = parseRequest(ask);
    const planned = planSteps(ask, request);
    if (!planned.length || !isExplicit(ask, request)) continue;
    checked++;
    if (waits) {
      // The form asks for the missing color itself.
      assert.ok(!request.hex.length && swatchIndex(ask) < 0, id);
      continue;
    }
    // Planning a trial also shows the readings it is based on.
    const expected = calls.map(([name]) => steps[name]);
    assert.deepEqual(planned.filter(step => step !== "compare" || !planned.includes("trialStep")), expected, id);
    for (const [, input] of calls) if (input.batch_kg !== 230) assert.equal(request.kg, input.batch_kg, id);
  }
  assert.ok(checked >= 8, String(checked));
});
