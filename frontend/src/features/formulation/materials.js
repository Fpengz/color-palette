import { targetWorkflow } from "../extraction/target.js";
import { $, escapeHtml } from "../../components/dom.js";
import { t } from "../../i18n/index.js";

export const materials = $("#materials");

export const defaults = [
  { nameKey: "materialNaturalResin", color: "#EFE9DB", available: 230, strength: 1, cost: 1.45, resin: true },
  { nameKey: "materialCarbonBlack", color: "#121416", available: 12, strength: 10, cost: 5.20 },
  { nameKey: "materialSignalRed", color: "#D92F26", available: 18, strength: 10, cost: 7.10 },
  { nameKey: "materialWarmYellow", color: "#F2B92F", available: 15, strength: 8, cost: 6.85 },
  { nameKey: "materialUltramarine", color: "#214E9C", available: 15, strength: 8, cost: 7.40 },
];

export function addMaterial(item = { nameKey: "newPigment", color: "#808080", available: 10, strength: 8, cost: 5 }) {
  if (materials.children.length >= 12) return;
  const name = item.name ?? t(item.nameKey ?? "newPigment");
  const row = document.createElement("div");
  row.className = "material-row";
  row.dataset.nameKey = item.nameKey ?? "";
  row.innerHTML = `
    <input class="mat-name" value="${escapeHtml(name)}" data-label-key="materialName" aria-label="${t("materialName")}">
    <input class="mat-color" type="color" value="${item.color}" data-label-key="materialColor" aria-label="${t("materialColor")}">
    <label class="mat-field"><span data-i18n="available">${t("available")}</span><input class="mat-available" type="number" min="0" step="0.01" value="${item.available}" data-label-key="availableKg" aria-label="${t("availableKg")}"></label>
    <label class="mat-field"><span data-i18n="strength">${t("strength")}</span><input class="mat-strength" type="number" min="0.01" step="0.1" value="${item.strength}" data-label-key="relativeTintStrength" aria-label="${t("relativeTintStrength")}"></label>
    <label class="mat-field"><span data-i18n="costPerKg">${t("costPerKg")}</span><input class="mat-cost" type="number" min="0" step="0.01" value="${item.cost}" data-label-key="costPerKgLabel" aria-label="${t("costPerKgLabel")}"></label>
    <label class="mat-field"><span data-i18n="resinColumn">${t("resinColumn")}</span><input class="mat-resin" type="radio" name="resin"${item.resin ? " checked" : ""} data-label-key="isResin" aria-label="${t("isResin")}"></label>
    <button class="remove" type="button" data-i18n="removeMaterial" data-i18n-attribute="aria-label" aria-label="Remove material">×</button>`;
  row.querySelector(".mat-name").addEventListener("input", () => { row.dataset.nameKey = ""; });
  row.querySelector(".remove").addEventListener("click", () => {
    if (materials.children.length > 2) row.remove();
  });
  materials.appendChild(row);
}
defaults.forEach(addMaterial);
$("#addMaterial").addEventListener("click", () => addMaterial());

// A blank field keeps the default. Counted as 0, it would switch the rule off.
function resinShare() {
  const { value, defaultValue } = $("#resinShare");
  const share = Number(value === "" ? defaultValue : value);
  return share >= 0 && share <= 100 ? share : NaN;
}

export function mixPayload() {
  const { selectedTargetSource } = targetWorkflow.snapshot();
  return {
    target: $("#targetHex").value,
    target_source: selectedTargetSource,
    batch_kg: Number($("#batchMass").value),
    ingredients: [...materials.children].map(row => ({
      name: row.querySelector(".mat-name").value,
      color: row.querySelector(".mat-color").value,
      available_kg: Number(row.querySelector(".mat-available").value),
      strength: Number(row.querySelector(".mat-strength").value),
      cost_per_kg: Number(row.querySelector(".mat-cost").value),
      resin: row.querySelector(".mat-resin").checked,
    })),
    constraints: { minimum_resin_percent: resinShare() },
  };
}
