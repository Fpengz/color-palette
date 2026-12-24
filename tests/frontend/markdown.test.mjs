import test from "node:test";
import assert from "node:assert/strict";
import { parseInline, parseMarkdown } from "../../frontend/src/components/markdown.mjs";

const bold = text => ({ type: "bold", parts: [text] });

test("color axes and arithmetic are not mistaken for emphasis", () => {
  for (const text of [
    "Raise L* and lower a*, then check b*.", "ΔL*, Δa*, Δb* are signed", "L*a*b*", "目标 L* 60，a* 0，b* 2",
    "2 * 3 * 4", "a_b_c", "swatch #2", "-2.1 is darker",
  ]) assert.deepEqual(parseInline(text), [text], text);
  assert.deepEqual(parseInline("**L***: 60"), [bold("L*"), ": 60"]);
  assert.deepEqual(parseInline("Use *one* change"), ["Use ", { type: "italic", parts: ["one"] }, " change"]);
  assert.deepEqual(parseInline("**色差**为 0.07"), [bold("色差"), "为 0.07"]);
});

test("code is literal, and unfinished marks stay visible", () => {
  assert.deepEqual(parseInline("`**x**`"), [{ type: "code", text: "**x**" }]);
  assert.deepEqual(parseInline("**still typ"), ["**still typ"]);
  assert.deepEqual(parseMarkdown("```\nL* = 60\n**x**"), [{ type: "code", text: "L* = 60\n**x**" }]);
});

test("markup, links and images stay text", () => {
  assert.deepEqual(parseInline("<img src=x onerror=alert(1)>"), ["<img src=x onerror=alert(1)>"]);
  assert.deepEqual(parseInline("[docs](https://example.com/a)"), ["docs (https://example.com/a)"]);
  assert.deepEqual(parseInline("![x](https://example.com/a.png)"), ["x (https://example.com/a.png)"]);
});

test("blocks: headings, lists, nesting and tables", () => {
  const blocks = parseMarkdown("## Next\nFirst line\nsecond line\n\n1. Check\n   the lamp\n2. Repeat\n   - twice\n\n- a\n- b\n\n| Item | kg |\n|---|---:|\n| Red | 0.8 |\nDone");
  assert.deepEqual(blocks.map(block => block.type), ["heading", "paragraph", "list", "list", "table", "paragraph"]);
  assert.deepEqual(blocks[1].parts, ["First line\nsecond line"]);
  assert.equal(blocks[2].ordered, true);
  assert.deepEqual(blocks[2].items[0].parts, ["Check", "\n", "the lamp"]);
  assert.equal(blocks[2].items[1].blocks[0].items.length, 1);
  assert.deepEqual(blocks[4].rows, [[["Red"], ["0.8"]]]);
  assert.deepEqual(parseMarkdown("#D8503F is the target").map(block => block.type), ["paragraph"]);
  assert.deepEqual(parseMarkdown("1.5 kg of resin").map(block => block.type), ["paragraph"]);
  assert.equal(parseMarkdown("3. c\n4. d")[0].start, 3);
});

test("every cut-off point of a streamed reply can be parsed", () => {
  const text = "**Result**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- one\n  - two\n```\nx\n```\n`y` *z*";
  for (let end = 0; end <= text.length; end++) parseMarkdown(text.slice(0, end));
});
