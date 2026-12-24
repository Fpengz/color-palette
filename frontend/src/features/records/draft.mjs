// Form state keeps what was typed. Conversion to numbers happens on save.

const text = value => value ?? "";
const number = value => String(value ?? "").trim() === "" ? null : Number(value);

export const blankReading = () => ({ label: "", lab: ["", "", ""], spectrum: null });
export const blankMaterial = () => ({ material: "", lot: "", mass_g: "" });

const editReading = reading => ({
  label: reading.label,
  lab: reading.lab ? reading.lab.map(String) : ["", "", ""],
  spectrum: reading.spectrum,
});

export function jobDraft(job) {
  return {
    code: text(job?.code), customer_code: text(job?.customer_code), color_name: text(job?.color_name),
    resin: text(job?.resin), tolerance: text(job?.tolerance), formula: job?.formula ?? "de2000",
    conditions: { instrument: "", illuminant: "D65", observer: "10", geometry: "d:8", sci_sce: "SCI", ...job?.conditions },
    target: job ? editReading(job.target) : blankReading(),
    notes: text(job?.notes),
  };
}

export function sampleDraft(sample) {
  const process = sample?.process ?? {};
  return {
    adjustment: text(sample?.adjustment), operator: text(sample?.operator),
    materials: sample?.materials.length
      ? sample.materials.map(item => ({ ...item, mass_g: String(item.mass_g) })) : [blankMaterial()],
    process: {
      machine: text(process.machine), zone_temperatures: text(process.zone_temperatures),
      screw_rpm: text(process.screw_rpm), thickness_mm: text(process.thickness_mm), cooling: text(process.cooling),
    },
    readings: sample?.readings.length ? sample.readings.map(editReading) : [blankReading()],
  };
}

// A new round starts from the last recipe. Its readings and reason must be new.
export function nextRound(previous) {
  return { ...sampleDraft(previous), adjustment: "", readings: [blankReading()] };
}

const emptyReading = reading => !reading.spectrum && reading.lab.every(value => String(value).trim() === "");
const readingPayload = reading => reading.spectrum
  ? { label: reading.label, spectrum: reading.spectrum }
  : { label: reading.label, lab: reading.lab.map(number) };

export const jobPayload = draft => ({
  ...draft, tolerance: number(draft.tolerance), target: readingPayload(draft.target),
});

export const samplePayload = draft => ({
  ...draft,
  materials: draft.materials
    .filter(item => item.material.trim() || item.lot.trim() || String(item.mass_g).trim())
    .map(item => ({ ...item, mass_g: number(item.mass_g) })),
  process: {
    ...draft.process,
    screw_rpm: number(draft.process.screw_rpm), thickness_mm: number(draft.process.thickness_mm),
  },
  readings: draft.readings.filter(item => !emptyReading(item)).map(readingPayload),
});

// Accept a Lab triple copied from instrument software or a spreadsheet.
export function labTriple(value) {
  const parts = value.trim().split(/[\s,;，]+/);
  return parts.length === 3 && parts.every(part => /^[+-]?(\d+\.?\d*|\.\d+)$/.test(part)) ? parts : null;
}

export function shares(materials) {
  const masses = new Map();
  let total = 0;
  for (const { material, mass_g } of materials) {
    const mass = Number(mass_g);
    if (!material.trim() || !(mass > 0)) continue;
    masses.set(material.trim(), (masses.get(material.trim()) ?? 0) + mass);
    total += mass;
  }
  return new Map([...masses].map(([name, mass]) => [name, { mass, share: mass / total * 100 }]));
}

// One row per material across all rounds, marking shares that differ from the round before.
export function recipeRows(samples) {
  const rounds = samples.map(sample => shares(sample.materials));
  const names = [...new Set(rounds.flatMap(round => [...round.keys()]))];
  return names.map(name => ({
    name,
    cells: rounds.map((round, index) => {
      const share = round.get(name)?.share ?? 0;
      const before = index ? rounds[index - 1].get(name)?.share ?? 0 : share;
      const change = share - before;
      return { share, change: Math.abs(change) < 0.0005 ? 0 : change };
    }),
  }));
}

// Pigment loadings are small, so keep enough digits to see a correction.
export const formatShare = value => value === 0 ? "—" : value.toFixed(value < 1 ? 4 : 2) + "%";
export function signed(value, digits = 2) {
  const rounded = Number(value.toFixed(digits)) || 0;
  return (rounded > 0 ? "+" : "") + rounded.toFixed(digits);
}

// Screen preview only. Out-of-range colors are clipped to sRGB.
export function labToHex([l, a, b]) {
  const fy = (l + 16) / 116;
  const xyz = [[fy + a / 500, 0.95047], [fy, 1], [fy - b / 200, 1.08883]].map(([f, white]) =>
    white * (f > 6 / 29 ? f ** 3 : 3 * (6 / 29) ** 2 * (f - 4 / 29)));
  const matrix = [[3.2404542, -1.5371385, -0.4985314], [-0.969266, 1.8760108, 0.041556], [0.0556434, -0.2040259, 1.0572252]];
  return "#" + matrix.map(row => {
    const linear = Math.min(1, Math.max(0, row.reduce((sum, value, index) => sum + value * xyz[index], 0)));
    const encoded = linear <= 0.0031308 ? 12.92 * linear : 1.055 * linear ** (1 / 2.4) - 0.055;
    return Math.round(encoded * 255).toString(16).padStart(2, "0");
  }).join("");
}

export function decodeText(buffer) {
  const bytes = new Uint8Array(buffer);
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("gb18030").decode(bytes);
  }
}

export function route(hash) {
  const [kind, id, view, item] = hash.replace(/^#\/?/, "").split("/");
  if (kind === "new") return { view: "jobForm" };
  if (kind !== "job" || !/^\d+$/.test(id ?? "")) return { view: "jobs" };
  if (view === "edit") return { view: "jobForm", job: Number(id) };
  if (view === "sample") return { view: "sample", job: Number(id), sample: /^\d+$/.test(item ?? "") ? Number(item) : null };
  return { view: "job", job: Number(id) };
}
