import test from "node:test";
import assert from "node:assert/strict";
import { parseRequest, planSteps, swatchIndex } from "../../frontend/src/features/assistant/intent.mjs";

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
  const text = "Prepare my reference";
  assert.deepEqual(planSteps(text, parseRequest(text), "x.jpg", ["formula", "viewer"]),
    ["viewer", "formula"]);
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
