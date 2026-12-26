import { $, escapeHtml } from "../../components/dom.js";
import { t, fillTemplate, translations, currentLocale } from "../../i18n/index.js";

export let lastResult = null;

function qualityText(quality) {
  const key = `quality${quality.replace(/\s+/g, "")}`;
  return t(key).toUpperCase();
}

// Reasons carry a stable code plus parameters so both locales can explain the
// same finding; the English message from the API is the fallback.
function explanationText(entry) {
  const key = `${entry.kind}_${entry.code}`;
  const template = translations[currentLocale][key] ?? translations.en[key];
  if (!template) return entry.message;
  // Constraint identifiers arrive as codes so they can be named in either language.
  const params = { ...entry.params };
  if (Array.isArray(params.active_constraints)) {
    params.active_constraints = params.active_constraints.map(code => t(`constraint_${code}`));
  }
  if (params.constraint) params.constraint = t(`constraint_${params.constraint}`);
  return fillTemplate(template, params);
}

// One sentence for each cause of a miss. The panel and the chat share it.
export function reasonText(reason) {
  const text = explanationText({ ...reason, kind: "reason" });
  const exhausted = reason.params?.exhausted_materials;
  return exhausted?.length ? `${text} ${fillTemplate(t("exhaustedMaterials"), { materials: exhausted })}` : text;
}

function renderReachability(data) {
  const panel = $("#reachability");
  const reachability = data.target_reachability;
  if (!reachability || reachability.status === "reachable") {
    panel.hidden = true;
    panel.innerHTML = "";
    return;
  }
  const statusKey = reachability.status === "unreachable" ? "statusUnreachable" : "statusApproximate";
  const reasons = reachability.reasons.map(item => `<li>${escapeHtml(reasonText(item))}</li>`).join("");
  const suggestions = reachability.suggestions
    .map(item => `<li>${escapeHtml(explanationText({ ...item, kind: "suggestion" }))}</li>`)
    .join("");
  panel.innerHTML = `
    <div class="why-head"><span>${escapeHtml(t("whyTitle"))}</span></div>
    <p class="why-status">${escapeHtml(fillTemplate(t(statusKey), { delta_e: reachability.delta_e.toFixed(2) }))}</p>
    <ul class="why-list">${reasons}</ul>
    ${suggestions ? `<div class="why-head"><span>${escapeHtml(t("whatToChange"))}</span></div><ul class="why-list why-fix">${suggestions}</ul>` : ""}`;
  panel.hidden = false;
}

export function renderResult(data, scroll = true) {
  $("#resultCard").hidden = false;
  lastResult = data;
  $("#targetVisual").style.background = data.target.hex;
  $("#resultVisual").style.background = data.predicted.hex;
  $("#deltaE").textContent = `${data.delta_e_metric === "CIEDE2000" ? "ΔE00" : "ΔE"} ${data.delta_e.toFixed(2)}`;
  $("#quality").textContent = qualityText(data.quality);
  $("#scoreHelp").textContent = data.delta_e < 2 ? t("scoreClose") : t("scoreNoMatch");
  renderReachability(data);
  $("#recipe").innerHTML = data.recipe.filter(row => row.mass_kg > 0).map(row => `
    <div class="recipe-row"><i style="background:${row.color}"></i><div><b>${escapeHtml(row.name)}</b><span>${row.percentage.toFixed(3)}% · ${t("estimatedCost")} $${row.cost.toFixed(2)}</span></div><strong>${row.mass_kg.toFixed(4)} kg</strong></div>`).join("");
  const totalMass = data.total_mass_kg ?? data.batch_kg;
  $("#resultTotal").innerHTML = `<span>${t("totalBatch")} · ${t("estimatedTotal")} $${data.total_cost.toFixed(2)}</span><b>${totalMass.toFixed(4)} kg</b>`;
  if (scroll) $("#resultCard").scrollIntoView({ behavior: "smooth", block: "center" });
}

export function clearResult() {
  lastResult = null;
}
