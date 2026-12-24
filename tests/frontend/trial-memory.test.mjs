import test from "node:test";
import assert from "node:assert/strict";
import { recallTrials } from "../../frontend/src/features/trials/trial-memory.mjs";

test("recall prioritizes target distance, then recency, and limits context", () => {
  const records = [50, 51, 50, 60].map((L, time) => ({target: [L, 0, 0], time}));
  assert.deepEqual(recallTrials(records, [50, 0, 0]), [records[2], records[0]]);
  assert.deepEqual(recallTrials(records, [50, 3.1, 0]), []);
  assert.deepEqual(recallTrials(records, [60, 0, -3]), [records[3]]);
});
