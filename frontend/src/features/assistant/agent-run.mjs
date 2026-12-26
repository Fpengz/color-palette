// Read one server-side assistant run. Each line of the response is one JSON event.
export async function streamRun(body, { headers, signal, onEvent }) {
  const response = await fetch("/api/agent/runs", {
    method: "POST", headers, signal, body: JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw runError(data.detail?.code);
  }
  const decoder = new TextDecoder();
  const reader = response.body.getReader();
  let pending = "";
  for (;;) {
    const { done, value } = await reader.read();
    signal.throwIfAborted();
    pending += decoder.decode(value, { stream: !done });
    const lines = pending.split("\n");
    pending = lines.pop();
    for (const line of lines) {
      if (!line) continue;
      const event = JSON.parse(line);
      if (event.type === "error") throw runError(event.code);
      await onEvent(event);
      if (event.type === "done") return;
    }
    // A run always ends with "done" or "error".
    if (done) throw runError("model_interrupted");
  }
}

function runError(code) {
  return Object.assign(new Error(code || "run_failed"), { code });
}

// Returns false when the run ended before the message reached it.
export async function sendToRun(id, text) {
  try {
    const response = await fetch(`/api/agent/runs/${id}/messages`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    return response.ok;
  } catch {
    return false;
  }
}

const steps = {
  mix_recipe: "formula", compare_colors: "compare", check_recipe: "compare",
  compare_previous: "progressStep", plan_trial: "trialStep", remember_shop: "shopStep",
};
const shown = { palette: "viewer", spectrum: "emission", notes: "memory" };

// Name the step shown for a tool call. ask_user has none, since its question is the reply.
export function stepFor({ name, arguments: input }) {
  return name === "show" ? shown[input.item] : steps[name];
}

// Describe the open work. Shade records are never part of it.
export function runWorkspace({
  viewer, fileName, caption, readings, digital, baseline, emission, formula,
  inventory, batch, resinShare, shop, notes, trials, pastChats,
}) {
  const workspace = {
    inventory, digital_readings: !!digital, shop: shop || {}, notes: (notes || "").slice(0, 800),
    trials: (trials || "").slice(0, 1200), past_chats: pastChats || "",
  };
  if (batch > 0) workspace.batch_kg = batch;
  if (resinShare >= 0 && resinShare <= 100) workspace.minimum_resin_percent = resinShare;
  if (viewer) {
    workspace.palette = {
      source: viewer.source || "full_frame", selected: viewer.target || null,
      colors: viewer.palette.map(([hex, share]) => {
        const percent = parseFloat(share);
        return { hex, share: percent >= 0 ? percent : null };
      }),
      file_name: (fileName || "").slice(0, 200), caption: (caption || "").slice(0, 200),
      warnings: viewer.warnings || [],
    };
  }
  if (readings) workspace.readings = { target: readings.target, measured: readings.measured };
  if (baseline) workspace.baseline = baseline;
  if (emission) {
    workspace.spectrum = {
      peak_nm: emission.first_max_nm, intensity: emission.intensity, points: emission.count,
    };
  }
  if (formula?.estimate_kg.length) {
    const total = formula.estimate_kg.reduce((sum, [, mass]) => sum + mass, 0);
    workspace.recipe = {
      target: formula.target, predicted: formula.predicted, delta_e_00: formula.delta,
      batch_kg: formula.batch_kg || total, comparison_lab: formula.comparison_lab || null,
      ingredients: formula.estimate_kg.map(([name, mass]) => ({
        name: name.slice(0, 80), mass_kg: mass, percentage: +(mass / total * 100).toFixed(3),
      })),
    };
  }
  return workspace;
}
