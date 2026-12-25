import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";
import { drawSpectrum } from "./plot.js";
import { spectrum } from "./spectrum.mjs";

$("#samples").oninput = () => {
  const result = spectrum($("#samples").value);
  const panel = $("#spectrum");
  $("#useLight").disabled = !result;
  panel.textContent = result ? "" : t("badCsv");
  if (!result) return;
  drawSpectrum(panel, result);
};

$("#sampleLight").onclick = () => {
  $("#samples").value = Array.from({ length: 81 }, (_, i) => {
    const nm = 380 + i * 5;
    const y = Math.exp(-(((nm - 450) / 16) ** 2)) + 0.65 * Math.exp(-(((nm - 565) / 75) ** 2));
    return nm + ", " + y.toFixed(4);
  }).join("\n");
  $("#samples").oninput();
};
$("#csv").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  $("#samples").value = file.size <= 64000 ? await file.text().catch(() => "") : "";
  $("#samples").oninput();
  event.target.value = "";
};
