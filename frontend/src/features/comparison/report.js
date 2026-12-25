import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";

const labDirections = [
  ["L", "labDark", "labLight"],
  ["a", "labGreen", "labRed"],
  ["b", "labBlue", "labYellow"],
];

export function renderLabReport({ delta_e_00: distance, delta_lab: errors, visibility }) {
  const format = value => value !== 0 && Math.abs(value) < 0.005
    ? value.toExponential(1) : value.toFixed(2);
  $("#labScore").textContent = format(distance);
  $("#labMessage").textContent = errors.every(v => v === 0) ? t("labSame")
    : [visibility && t("visibility_" + visibility), t("labDiff")].filter(Boolean).join(". ");
  labDirections.forEach(([axis, negative, positive], index) => {
    const value = errors[index];
    const row = document.createElement("div");
    const label = document.createElement("b");
    label.textContent = `Δ${axis}* ${value > 0 ? "+" : ""}${format(value)}`;
    row.append(label, t(value === 0 ? "labEven" : value < 0 ? negative : positive));
    $("#labAdvice").append(row);
  });
}
