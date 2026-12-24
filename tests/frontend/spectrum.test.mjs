import test from "node:test";
import assert from "node:assert/strict";
import { spectrum } from "../../frontend/src/features/spectrum/spectrum.mjs";

test("reports the first measured maximum without interpolating", () => {
  const data = spectrum("wavelength,intensity\r\n380,0\r\n450,2e-1\r\n780,.2");
  assert.equal(data.wavelength, 450);
  assert.equal(data.peak, 0.2);
  assert.equal(data.points.length, 3);
});

test("rejects invalid or ambiguous emission data", () => {
  for (const rows of ["", "400 1", "400 1\n400 2", "500 1\n400 2", "400 -1\n450 2",
    "379 0\n781 1", "380 0\n500 0", "400 1e500\n500 2", "400,1,3\n500,2"]) {
    assert.equal(spectrum(rows), null);
  }
});
