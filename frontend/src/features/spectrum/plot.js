import { t } from "../../i18n/index.js";

const colors = ["#ad72ff","#7344ff","#286aff","#00c7fb","#1adc98","#e3df27","#ff9424","#ff475b","#fa78c9"];
export const stops = colors.map((color, i) => `<stop offset="${i / 8}" stop-color="${color}"/>`).join("");

let plotId = 0;
export function drawSpectrum(panel, result) {
  const { peak, points, wavelength } = result;
  const line = points.map(([nm, power]) => [nm - 380, 100 - power / peak * 98].join(",")).join(" ");
  const gradient = "visible" + ++plotId;
  const plot = document.createElement("div");
  plot.innerHTML = `<svg viewBox="0 0 400 108" aria-hidden="true">
    <defs><linearGradient id="${gradient}">${stops}</linearGradient></defs>
    <polyline fill="none" stroke="currentColor" stroke-width="1.6" points="${line}"/>
    <rect y="102" width="400" height="5" fill="url(#${gradient})"/></svg>`;
  panel.append(plot, "380 – 780 nm · ", t("peak"), " ", wavelength, " nm · ", peak);
}

export function spectrumContext({ points, peak, wavelength }) {
  return {
    first_max_nm: wavelength, intensity: peak, count: points.length,
    sampled_nm_intensity: points.filter((_, i) => i % Math.ceil(points.length / 32) === 0),
  };
}
