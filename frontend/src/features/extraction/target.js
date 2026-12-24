import { createTargetWorkflow } from "./target-workflow.mjs";
import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";

export const targetWorkflow = createTargetWorkflow();

export function updateCalculateState() {
  $("#calculate").disabled = !targetWorkflow.snapshot().targetSelected;
  if ($("#calculate").disabled) $("#useMix").disabled = true;
}

export function setTarget(hex, payload = null, source = "manual") {
  if (!/^#[0-9A-F]{6}$/i.test(hex)) return;
  hex = hex.toUpperCase();
  targetWorkflow.selectTarget(source, payload);
  $("#targetHex").value = hex;
  $("#targetPicker").value = hex.toLowerCase();
  $("#targetVisual").style.background = hex;
  if (payload) {
    $("#colorMetrics").innerHTML = `
      <div><span>${t("rgb")}</span><b>${payload.rgb.join(", ")}</b></div>
      <div><span>${t("rgbaHex")}</span><b>${payload.hex8}</b></div>
      <div><span>${t("lab")}</span><b>${payload.lab.join(", ")}</b></div>`;
  } else {
    const rgb = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
    $("#colorMetrics").innerHTML = `<div><span>${t("rgb")}</span><b>${rgb.join(", ")}</b></div><div><span>${t("rgbaHex")}</span><b>${hex}FF</b></div><div><span>${t("lab")}</span><b>${t("calculatedOnMix")}</b></div>`;
  }
  $("#useMix").disabled = true;
  updateTargetSourceText();
  updateCalculateState();
}

function updateTargetSourceText() {
  const { selectedTargetSource } = targetWorkflow.snapshot();
  $("#targetSource").textContent = selectedTargetSource === "roi"
    ? t("selectedAnalyzedRegion")
    : selectedTargetSource === "full_frame"
      ? t("selectedFullFrame")
      : t("manualTarget");
}

$("#targetPicker").addEventListener("input", e => setTarget(e.target.value, null, "manual"));
$("#targetHex").addEventListener("change", e => setTarget(e.target.value, null, "manual"));
$("#copyHex").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("#targetHex").value);
  $("#copyHex").querySelector("span").textContent = t("copied");
  setTimeout(() => $("#copyHex").querySelector("span").textContent = t("copy"), 900);
});
