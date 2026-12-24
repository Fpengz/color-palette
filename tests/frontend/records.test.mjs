import assert from "node:assert/strict";
import test from "node:test";
import {
  decodeText, formatShare, jobDraft, jobPayload, labToHex, labTriple, nextRound, recipeRows, route, sampleDraft,
  samplePayload, signed,
} from "../../frontend/src/features/records/draft.mjs";

const saved = {
  adjustment: "More black", operator: "Li", process: { machine: "M1", screw_rpm: 300, thickness_mm: null },
  materials: [{ material: "PP", lot: "A", mass_g: 990 }, { material: "Black", lot: "B", mass_g: 10 }],
  readings: [{ label: "", lab: [50, 0, 0], spectrum: null }],
};

test("a new round keeps the recipe and process but not the readings or reason", () => {
  const draft = nextRound(saved);
  assert.equal(draft.materials[1].mass_g, "10");
  assert.equal(draft.process.machine, "M1");
  assert.equal(draft.adjustment, "");
  assert.deepEqual(samplePayload(draft).readings, []);
});

test("payloads drop empty rows, keep partial ones and send blank numbers as null", () => {
  const draft = sampleDraft();
  draft.materials = [{ material: " ", lot: "", mass_g: "" }, { material: "PP", lot: "", mass_g: "" }];
  const payload = samplePayload(draft);
  assert.deepEqual(payload.materials, [{ material: "PP", lot: "", mass_g: null }]);
  assert.equal(payload.process.thickness_mm, null);
  assert.deepEqual(samplePayload(sampleDraft(saved)).readings, [{ label: "", lab: [50, 0, 0] }]);
  const job = jobDraft();
  job.target.lab = ["0", "-0.4", "0"];
  assert.deepEqual(jobPayload(job).target, { label: "", lab: [0, -0.4, 0] });
});

test("recipe comparison combines lots and marks changed shares", () => {
  const next = structuredClone(saved);
  next.materials = [{ material: "PP", mass_g: 500 }, { material: "PP", mass_g: 480 }, { material: "White", mass_g: 20 }];
  const rows = recipeRows([saved, next]);
  assert.deepEqual(rows.map(row => row.name), ["PP", "Black", "White"]);
  assert.deepEqual(rows[0].cells.map(cell => cell.share), [99, 98]);
  assert.deepEqual(rows[1].cells.map(cell => cell.change), [0, -1]);
  assert.equal(rows[2].cells[1].change, 2);
});

test("the same recipe at another batch size is not a change", () => {
  const larger = { materials: saved.materials.map(item => ({ ...item, mass_g: item.mass_g * 3 })) };
  assert.ok(recipeRows([saved, larger]).every(row => row.cells[1].change === 0));
});

test("small shares and signed differences stay readable", () => {
  assert.equal(formatShare(0.0525), "0.0525%");
  assert.equal(formatShare(0), "—");
  assert.deepEqual([signed(1.234), signed(-0.5), signed(-0.001), signed(0.001)], ["+1.23", "-0.50", "0.00", "0.00"]);
});

test("pasted Lab triples accept common separators only", () => {
  assert.deepEqual(labTriple("52.1\t-0.4\t-1.2"), ["52.1", "-0.4", "-1.2"]);
  assert.deepEqual(labTriple("52.1, -.4, 1"), ["52.1", "-.4", "1"]);
  assert.equal(labTriple("52.1"), null);
  assert.equal(labTriple("L 52 1"), null);
});

test("screen colors stay neutral and clipped", () => {
  assert.equal(labToHex([100, 0, 0]), "#ffffff");
  assert.equal(labToHex([0, 0, 0]), "#000000");
  assert.equal(labToHex([53.585, 0, 0]), "#808080");
});

test("files saved by Chinese Excel are decoded", () => {
  assert.equal(decodeText(Uint8Array.from([0xb2, 0xa8, 0xb3, 0xa4]).buffer), "波长");
  assert.equal(decodeText(new TextEncoder().encode("波长").buffer), "波长");
  assert.equal(decodeText(Uint8Array.from([0xff, 0xfe, 0xe2, 0x6c]).buffer), "波");
});

test("addresses open the matching view", () => {
  assert.deepEqual(route(""), { view: "jobs" });
  assert.deepEqual(route("#/new"), { view: "jobForm" });
  assert.deepEqual(route("#/job/4"), { view: "job", job: 4 });
  assert.deepEqual(route("#/job/4/edit"), { view: "jobForm", job: 4 });
  assert.deepEqual(route("#/job/4/sample/new"), { view: "sample", job: 4, sample: null });
  assert.deepEqual(route("#/job/x"), { view: "jobs" });
});
